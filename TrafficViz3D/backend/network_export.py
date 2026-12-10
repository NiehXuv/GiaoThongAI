"""Read-only exporter of SUMO network, traffic lights, camera zones, and Google Maps segments for 3D rendering."""
import csv
import math
import os
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache

HERE = os.path.dirname(os.path.abspath(__file__))
VIZ_ROOT = os.path.dirname(HERE)
PROJECT_ROOT = os.path.dirname(VIZ_ROOT)
SIM_DIR = os.path.join(PROJECT_ROOT, "mo_phong_v11")
if SIM_DIR not in sys.path:
    sys.path.insert(0, SIM_DIR)

import json
import camera_data
import gmaps_data


def _parse_shape(shape_str, cx, cy):
    pts = []
    if not shape_str:
        return pts
    for tok in shape_str.strip().split():
        xs, ys = tok.split(",")[:2]
        pts.append([round(float(xs) - cx, 2), round(-(float(ys) - cy), 2)])
    return pts


def _poly_len(pts):
    tot = 0.0
    for i in range(1, len(pts)):
        tot += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
    return tot


def _interp_pt(a, b, t):
    return [round(a[0] + (b[0] - a[0]) * t, 2), round(a[1] + (b[1] - a[1]) * t, 2)]


def _slice_polyline(pts, lo, hi):
    if len(pts) < 2 or hi <= lo:
        return []
    out = []
    acc = 0.0
    for i in range(1, len(pts)):
        a, b = pts[i - 1], pts[i]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg < 1e-6:
            continue
        s0, s1 = acc, acc + seg
        if s1 >= lo and s0 <= hi:
            t0 = max(0.0, (lo - s0) / seg)
            t1 = min(1.0, (hi - s0) / seg)
            p0 = _interp_pt(a, b, t0)
            p1 = _interp_pt(a, b, t1)
            if not out or math.hypot(p0[0] - out[-1][0], p0[1] - out[-1][1]) > 0.05:
                out.append(p0)
            if math.hypot(p1[0] - out[-1][0], p1[1] - out[-1][1]) > 0.05:
                out.append(p1)
        acc = s1
    return out


def _center_polyline(lanes):
    """Compute approximate center polyline of an edge from its rightmost and leftmost lanes."""
    if not lanes:
        return []
    if len(lanes) == 1:
        return lanes[0]["shape"]
    a = lanes[0]["shape"]
    b = lanes[-1]["shape"]
    if len(a) == len(b):
        return [[round((p[0] + q[0]) * 0.5, 2), round((p[1] + q[1]) * 0.5, 2)] for p, q in zip(a, b)]
    mid = lanes[len(lanes) // 2]["shape"]
    return mid


@lru_cache(maxsize=1)
def get_network_data():
    net_path = os.path.join(SIM_DIR, "hcm_v10.net.xml")
    sig_map_path = os.path.join(SIM_DIR, "signal_map.json")
    root = ET.parse(net_path).getroot()
    sig_map = json.load(open(sig_map_path, encoding="utf-8"))
    tl_names = sig_map.get("tl_names", {})

    loc = root.find("location")
    bvals = [float(v) for v in loc.get("convBoundary").split(",")]
    min_x, min_y, max_x, max_y = bvals[0], bvals[1], bvals[2], bvals[3]
    cx = (min_x + max_x) * 0.5
    cy = (min_y + max_y) * 0.5

    edges = []
    edge_map = {}
    internal_lanes = {}
    pair_lookup = {}

    for e in root.findall("edge"):
        eid = e.get("id")
        if e.get("function") == "internal" or eid.startswith(":"):
            for ln in e.findall("lane"):
                internal_lanes[ln.get("id")] = _parse_shape(ln.get("shape"), cx, cy)
            continue
        lanes = []
        for ln in e.findall("lane"):
            lanes.append({
                "id": ln.get("id"),
                "index": int(ln.get("index", 0)),
                "width": float(ln.get("width", 3.2)),
                "length": float(ln.get("length", 0.0)),
                "speed": float(ln.get("speed", 11.11)),
                "shape": _parse_shape(ln.get("shape"), cx, cy),
            })
        lanes.sort(key=lambda l: l["index"])
        total_w = round(sum(l["width"] for l in lanes), 2)
        center = _center_polyline(lanes)
        rec = {
            "id": eid,
            "from": e.get("from"),
            "to": e.get("to"),
            "speed": lanes[0]["speed"] if lanes else 11.11,
            "length": lanes[0]["length"] if lanes else 0.0,
            "numLanes": len(lanes),
            "width": total_w,
            "center": center,
            "lanes": lanes,
            "opposite": None,
        }
        edges.append(rec)
        edge_map[eid] = rec
        pair_lookup[(rec["from"], rec["to"])] = eid

    for rec in edges:
        opp = pair_lookup.get((rec["to"], rec["from"]))
        if opp and opp != rec["id"]:
            rec["opposite"] = opp

    connections = {}
    tl_conns = {}
    edge_dirs = {}
    for c in root.findall("connection"):
        fr = c.get("from")
        to = c.get("to")
        if not fr or fr.startswith(":") or not to or to.startswith(":"):
            continue
        via = c.get("via")
        if via and f"{fr}>{to}" not in connections:
            connections[f"{fr}>{to}"] = via
        d = c.get("dir", "s")
        edge_dirs.setdefault(fr, set()).add(d)
        tl = c.get("tl")
        if tl:
            tl_conns.setdefault(tl, []).append({
                "from": fr,
                "to": to,
                "fromLane": int(c.get("fromLane", 0)),
                "toLane": int(c.get("toLane", 0)),
                "linkIndex": int(c.get("linkIndex")),
                "dir": d,
            })

    for rec in edges:
        rec["dirs"] = sorted(edge_dirs.get(rec["id"], set()))

    junctions = []
    traffic_lights = []
    for j in root.findall("junction"):
        jtype = j.get("type")
        if jtype == "internal":
            continue
        jid = j.get("id")
        pos = [round(float(j.get("x")) - cx, 2), round(-(float(j.get("y")) - cy), 2)]
        shape = _parse_shape(j.get("shape"), cx, cy)
        inc_edges = []
        for lid in (j.get("incLanes") or "").split():
            ed = lid.rsplit("_", 1)[0]
            if ed in edge_map and ed not in inc_edges:
                inc_edges.append(ed)
        jrec = {
            "id": jid,
            "type": jtype,
            "pos": pos,
            "shape": shape,
            "name": tl_names.get(jid, ""),
            "incEdges": inc_edges,
        }
        junctions.append(jrec)

        if jtype == "traffic_light":
            by_edge = {}
            for c in tl_conns.get(jid, []):
                by_edge.setdefault(c["from"], []).append(c)
            approaches = []
            for fe, clist in by_edge.items():
                ed = edge_map.get(fe)
                if not ed or len(ed["center"]) < 2:
                    continue
                p_prev, p_end = ed["center"][-2], ed["center"][-1]
                dx, dz = p_end[0] - p_prev[0], p_end[1] - p_prev[1]
                mag = max(1e-6, math.hypot(dx, dz))
                approaches.append({
                    "fromEdge": fe,
                    "stopPos": p_end,
                    "dirVec": [round(dx / mag, 4), round(dz / mag, 4)],
                    "laneCount": ed["numLanes"],
                    "width": ed["width"],
                    "linkIndices": sorted({c["linkIndex"] for c in clist}),
                    "dirs": sorted({c["dir"] for c in clist}),
                })
            traffic_lights.append({
                "id": jid,
                "name": tl_names.get(jid, jid),
                "pos": pos,
                "approaches": approaches,
            })

    # 17 camera zones (anchored identically to camera_data.write_detectors)
    camera_zones = []
    v6_dets = camera_data._v6_dets()
    for z in camera_data.zones():
        anchor_end = "before" in z["role"]
        d0 = v6_dets.get(z["dets"][0]) if z["dets"] else None
        if not d0:
            continue
        lane_id = d0["lane"]
        ed_id = lane_id.rsplit("_", 1)[0]
        ed = edge_map.get(ed_id)
        if not ed:
            continue
        ln_len = ed["length"]
        a, b = float(d0["pos"]), float(d0["endPos"])
        if anchor_end and ed_id == z["edge"]:
            a, b = ln_len - (z["edge_len_v6"] - a), ln_len - (z["edge_len_v6"] - b)
        a, b = max(0.0, min(a, ln_len - 1.0)), max(0.0, min(b, ln_len))
        poly = _slice_polyline(ed["center"], a, b)
        if len(poly) >= 2:
            mid = poly[len(poly) // 2]
            camera_zones.append({
                "camera": z["camera"],
                "cameraId": z["camera_id"],
                "zone": z["zone"],
                "role": z["role"].split(" (")[0],
                "edge": ed_id,
                "width": ed["width"],
                "polyline": poly,
                "center": mid,
            })

    # 20 Google Maps segments
    gmaps_segments = []
    for seg_name, seg in gmaps_data.segments().items():
        polylines = []
        for ed_id, (lo, hi) in seg["edges"].items():
            ed = edge_map.get(ed_id)
            if not ed:
                continue
            poly = _slice_polyline(ed["center"], float(lo), float(hi))
            if len(poly) >= 2:
                polylines.append({
                    "edge": ed_id,
                    "width": ed["width"],
                    "polyline": poly,
                })
        if polylines:
            gmaps_segments.append({
                "name": seg_name,
                "street": seg["street"],
                "direction": seg["direction"],
                "polylines": polylines,
            })

    return {
        "bounds": {
            "cx": round(cx, 2),
            "cy": round(cy, 2),
            "width": round(max_x - min_x, 2),
            "height": round(max_y - min_y, 2),
            "minX": round(min_x - cx, 2),
            "maxX": round(max_x - cx, 2),
            "minZ": round(-(max_y - cy), 2),
            "maxZ": round(-(min_y - cy), 2),
        },
        "edges": edges,
        "internalLanes": internal_lanes,
        "connections": connections,
        "junctions": junctions,
        "trafficLights": traffic_lights,
        "cameraZones": camera_zones,
        "gmapsSegments": gmaps_segments,
    }
