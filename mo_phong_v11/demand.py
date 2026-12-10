#!/usr/bin/env python3
"""
Nhu cau xe "camera" cho mang v10: xe vao tu canh BIEN, ra o canh bien, luu luong moi tuyen hieu chuan theo camera.

  Tuyen (camera/demand_routes.json, tao bang build_routes()):
    * od_*  : duong ngan nhat giua moi cap (canh vao bien, canh ra bien)
    * cv_*  : moi canh ma khong duong ngan nhat nao di qua (Alexandre de Rhodes, Han Thuyen, Cong xa Paris, ...)
              co them mot tuyen "vao bien -> canh do -> ra bien" ngan nhat, de canh nao cung co xe.
  Luu luong (camera/demand_calib.json, tao bang calibrate_demand.py): {loai ngay: {khung gio: {tuyen: xe/gio}}}
  Neu chua hieu chuan thi moi tuyen 30 xe/gio.

  Loai xe: theo camera/sumo_vtypes_hcmc.add.xml (xe may, o to, buyt, xe tai nho). Ti le ban ngay 43/50/3/5 %,
  ban dem (khuya, sang som, toi) 37/55/2/6 % - theo ghi chu cua nhom du lieu. Can --lateral-resolution 0.8.
"""
import json, os
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTES_JSON = os.path.join(HERE, "camera", "demand_routes.json")
CALIB_JSON = os.path.join(HERE, "camera", "demand_calib.json")
GMAPS_CALIB_JSON = os.path.join(HERE, "gmaps", "demand_calib_gmaps.json")   # v11: camera + Google Maps (calibrate_demand.py --gmaps)
VTYPES_ADD = os.path.join(HERE, "camera", "sumo_vtypes_hcmc.add.xml")
DEFAULT_VPH = 30.0
NIGHT_MIX = "0.37 0.55 0.02 0.06"
LATERAL_RES = "0.8"


def vtype_xml():
    """cac <vType> xe thuong + 2 phan bo hon hop (ngay / dem), lay tu file cua nhom du lieu"""
    root = ET.parse(VTYPES_ADD).getroot()
    out = [ET.tostring(v, encoding="unicode").strip() for v in root.findall("vType")]
    dist = root.find("vTypeDistribution")
    out.append(f'<vTypeDistribution id="hcmc_mix_day" vTypes="{dist.get("vTypes")}" probabilities="{dist.get("probabilities")}"/>')
    out.append(f'<vTypeDistribution id="hcmc_mix_night" vTypes="{dist.get("vTypes")}" probabilities="{NIGHT_MIX}"/>')
    return "\n".join(out)


def boundary(net):
    E = net.getEdges()
    src = [e for e in E if len(e.getFromNode().getIncoming()) == 0 or all(x.getFromNode() == e.getToNode() for x in e.getFromNode().getIncoming())]
    dst = [e for e in E if len(e.getToNode().getOutgoing()) == 0 or all(x.getToNode() == e.getFromNode() for x in e.getToNode().getOutgoing())]
    return src, dst


def build_routes(net):
    src, dst = boundary(net)
    R, cov = {}, set()
    for a in src:
        for b in dst:
            if a.getFromNode() == b.getToNode():
                continue
            p, _ = net.getShortestPath(a, b, vClass="passenger")
            if p:
                R[f"od_{a.getID()}__{b.getID()}"] = [x.getID() for x in p]
                cov.update(x.getID() for x in p)
    for e in net.getEdges():
        if e.getID() in cov:
            continue
        best = None
        for a in src:
            p1, c1 = net.getShortestPath(a, e, vClass="passenger")
            if not p1:
                continue
            for b in dst:
                p2, c2 = net.getShortestPath(e, b, vClass="passenger")
                if p2 and (best is None or c1 + c2 < best[0]) and len(set(x.getID() for x in p1[:-1]) & set(x.getID() for x in p2[1:])) == 0:
                    best = (c1 + c2, [x.getID() for x in p1] + [x.getID() for x in p2[1:]])
        if best:
            R[f"cv_{e.getID()}"] = best[1]
            cov.update(best[1])
    return R


_R = None
_W = None


def routes(net=None):
    global _R
    if _R is None:
        if os.path.exists(ROUTES_JSON):
            _R = json.load(open(ROUTES_JSON, encoding="utf-8"))
        else:
            _R = build_routes(net)
            json.dump(_R, open(ROUTES_JSON, "w", encoding="utf-8"), indent=0)
    return _R


def calib():
    global _W
    if _W is None:
        _W = json.load(open(CALIB_JSON, encoding="utf-8")) if os.path.exists(CALIB_JSON) else {}
    return _W


_WG = None


def calib_gmaps():
    global _WG
    if _WG is None:
        _WG = json.load(open(GMAPS_CALIB_JSON, encoding="utf-8")) if os.path.exists(GMAPS_CALIB_JSON) else {}
    return _WG


def weights(day, period, source="camera"):
    """{tuyen: xe/gio} cho loai ngay + khung gio (chua hieu chuan: 30 xe/gio moi tuyen)
    source="gmaps": luu luong hieu chuan theo camera + Google Maps neu khung gio do co, khong thi luu luong camera"""
    if source == "gmaps":
        w = calib_gmaps().get("flows", {}).get(day, {}).get(period)
        if w:
            return dict(w)
    w = calib().get("flows", {}).get(day, {}).get(period)
    return dict(w) if w else {r: DEFAULT_VPH for r in routes()}


def exit_factors(day, period):
    """{canh ra bien: he so toc do} (v11): mo phong tac PHIA NGOAI mang (hang xe don nguoc tu ngoai vao) theo muc tac Google;
    {} neu khung gio chua hieu chuan Google"""
    return dict(calib_gmaps().get("exits", {}).get(day, {}).get(period) or {})


def has_gmaps(day, period):
    return bool(calib_gmaps().get("flows", {}).get(day, {}).get(period))


def is_calibrated(day, period):
    return bool(calib().get("flows", {}).get(day, {}).get(period))
