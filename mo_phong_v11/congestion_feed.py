#!/usr/bin/env python3
"""
Dua du lieu "mau tac duong" (kieu Google Maps / TomTom / HERE) vao mo hinh SUMO.

Du lieu loai nay cho biet TOC DO (hoac 3-4 muc: thong thoang / cham / un tac) tren tung doan duong,
KHONG cho so xe, khong theo lan, cap nhat vai chuc giay - vai phut. Vi vay no hop de:
  (1) HIEU CHUAN NHU CAU cua mo phong (digital twin): suy ra cac luong xe sao cho muc un tac mo phong
      khop voi muc un tac quan sat  -> ham calibrate()
  (2) chon CHUONG TRINH DEN theo gio / theo muc un tac cua khu vuc (khong phai dieu khien tung giay)
Khong thay duoc camera/cam bien tai nut cho viec chon pha tung vai giay.

Cac nguon (provider) -> danh sach Observation(edge, ratio hoac level):
  CsvProvider           : file CSV  edge,level  hoac  edge,ratio     (da kiem thu)
  GoogleRoutesProvider  : Google Routes API computeRoutes + TRAFFIC_ON_POLYLINE  (MOI kiem thu bang du lieu gia lap,
                          CHUA goi that vi can API key; xem ghi chu trong lop)
Muc -> ti le toc do: NORMAL>=0.75, SLOW 0.4..0.75, TRAFFIC_JAM<0.4  (nguong tu dat, Google khong cong bo nguong)
"""
import csv, json, math, os, sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

LEVELS = ["NORMAL", "SLOW", "TRAFFIC_JAM"]          # ten muc theo Google Routes API
LEVEL_RATIO = {"NORMAL": 0.9, "SLOW": 0.55, "TRAFFIC_JAM": 0.2}   # ti le dai dien khi chi co muc
T_NORMAL, T_SLOW = 0.75, 0.40


def ratio_to_level(r: float) -> str:
    return "NORMAL" if r >= T_NORMAL else ("SLOW" if r >= T_SLOW else "TRAFFIC_JAM")


def level_index(l: str) -> int:
    return LEVELS.index(l)


@dataclass
class Observation:
    edge: str
    level: str
    ratio: Optional[float] = None


# ------------------------------------------------------------------ providers
class CsvProvider:
    """CSV co cot `edge` va (`level` hoac `ratio`)."""

    def __init__(self, path):
        self.path = path

    def fetch(self) -> List[Observation]:
        out = []
        for row in csv.DictReader(open(self.path, encoding="utf-8")):
            if row.get("ratio"):
                r = float(row["ratio"]); out.append(Observation(row["edge"], ratio_to_level(r), r))
            else:
                lv = row["level"].strip().upper()
                if lv not in LEVELS:
                    raise ValueError(f"muc khong hop le: {lv}")
                out.append(Observation(row["edge"], lv, LEVEL_RATIO[lv]))
        return out


def decode_polyline(s: str):
    """giai ma encoded polyline (thuat toan chuan cua Google), tra ve [(lat,lng)]"""
    pts, i, lat, lng = [], 0, 0, 0
    while i < len(s):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(s[i]) - 63; i += 1
                result |= (b & 0x1F) << shift; shift += 5
                if b < 0x20:
                    break
            d = ~(result >> 1) if result & 1 else result >> 1
            if which == 0: lat += d
            else: lng += d
        pts.append((lat / 1e5, lng / 1e5))
    return pts


class GoogleRoutesProvider:
    """
    Dung Google Routes API (computeRoutes) voi extraComputations=TRAFFIC_ON_POLYLINE.
    Tai lieu (da doc): travelMode DRIVE/TWO_WHEELER; routingPreference TRAFFIC_AWARE hoac TRAFFIC_AWARE_OPTIMAL;
    field mask routes.travelAdvisory.speedReadingIntervals; moi interval co speed in {NORMAL,SLOW,TRAFFIC_JAM}
    va startPolylinePointIndex (bao gom) / endPolylinePointIndex (khong bao gom). Tinh phi theo goi 'Routes Preferred'.
    CHUA GOI THAT (can API key + billing) -> chi kiem thu parse() bang phan hoi gia lap dung cau truc tai lieu.
    Luu y: dieu khoan Google Maps Platform co han che ve luu tru/su dung lai du lieu - can doc truoc khi dung that.

    corridors: danh sach {"origin":(lat,lng), "destination":(lat,lng), "edges":[ten canh SUMO doc tuyen]}
    Ban chat: yeu cau 1 tuyen, nhan lai mau theo tung doan polyline, gan cho canh SUMO gan nhat.
    """
    URL = "https://routes.googleapis.com/directions/v2:computeRoutes"

    def __init__(self, api_key: str, corridors: Sequence[dict], net=None):
        self.key, self.corridors, self.net = api_key, corridors, net

    def request_body(self, c):
        ll = lambda p: {"location": {"latLng": {"latitude": p[0], "longitude": p[1]}}}
        return {"origin": ll(c["origin"]), "destination": ll(c["destination"]), "travelMode": "DRIVE",
                "routingPreference": "TRAFFIC_AWARE_OPTIMAL", "extraComputations": ["TRAFFIC_ON_POLYLINE"]}

    def headers(self):
        return {"Content-Type": "application/json", "X-Goog-Api-Key": self.key,
                "X-Goog-FieldMask": "routes.polyline.encodedPolyline,routes.travelAdvisory.speedReadingIntervals"}

    def fetch(self) -> List[Observation]:
        import urllib.request
        obs = []
        for c in self.corridors:
            req = urllib.request.Request(self.URL, json.dumps(self.request_body(c)).encode(), self.headers())
            resp = json.load(urllib.request.urlopen(req, timeout=15))
            obs += self.parse(resp, c)
        return obs

    def parse(self, resp: dict, corridor: dict) -> List[Observation]:
        """phan hoi -> quan sat theo canh SUMO. Moi canh nhan muc xau nhat phu >=30% chieu dai doan polyline gan no."""
        route = resp["routes"][0]
        pts = decode_polyline(route["polyline"]["encodedPolyline"])
        intervals = route.get("travelAdvisory", {}).get("speedReadingIntervals", [])
        nseg = len(pts) - 1
        level_seg = ["NORMAL"] * nseg       # moi doan polyline k noi pts[k]->pts[k+1]; khong co interval = thong thoang
        for iv in intervals:                # start bao gom, end KHONG bao gom (theo tai lieu) -> phu cac doan k in [start, end)
            a = iv.get("startPolylinePointIndex", 0); b = iv.get("endPolylinePointIndex", len(pts))
            for k in range(a, min(b, nseg)):
                if level_index(iv["speed"]) > level_index(level_seg[k]):
                    level_seg[k] = iv["speed"]
        edges = corridor["edges"]
        length = {e: {l: 0.0 for l in LEVELS} for e in edges}       # chieu dai (m) tung muc tren moi canh
        for k in range(nseg):               # gan diem giua doan cho canh SUMO gan nhat
            lat = (pts[k][0] + pts[k + 1][0]) / 2; lng = (pts[k][1] + pts[k + 1][1]) / 2
            x1, y1 = self.net.convertLonLat2XY(pts[k][1], pts[k][0]); x2, y2 = self.net.convertLonLat2XY(pts[k + 1][1], pts[k + 1][0])
            seg_len = math.hypot(x2 - x1, y2 - y1)
            e = self._nearest_edge(lat, lng, edges)
            length[e][level_seg[k]] += seg_len
        out = []
        for e in edges:
            tot = sum(length[e].values())
            lv = "NORMAL"
            if tot > 0:                     # muc xau nhat phu >= 30% chieu dai canh (bo qua doan noi ngan tai nut)
                for cand in reversed(LEVELS):
                    if sum(length[e][l] for l in LEVELS[level_index(cand):]) >= 0.3 * tot:
                        lv = cand; break
            out.append(Observation(e, lv, LEVEL_RATIO[lv]))
        return out

    def _nearest_edge(self, lat, lng, edges):
        x, y = self.net.convertLonLat2XY(lng, lat)
        best, bd = edges[0], 1e18
        for e in edges:
            ed = self.net.getEdge(e)
            from sumolib.geomhelper import distancePointToPolygon
            d = distancePointToPolygon((x, y), ed.getShape())
            if d < bd:
                best, bd = e, d
        return best


# ------------------------------------------------------------------ do muc un tac trong mo phong
def sim_levels(traci, edges: Sequence[str], free_speed: Dict[str, float], acc: Dict[str, List[float]]):
    """goi moi buoc mo phong: tich luy toc do trung binh canh de sau tinh ti le/muc"""
    for e in edges:
        v = traci.edge.getLastStepMeanSpeed(e)
        n = traci.edge.getLastStepVehicleNumber(e)
        if n > 0:
            acc.setdefault(e, []).append(v / free_speed[e])


def summarize_levels(acc: Dict[str, List[float]], edges: Sequence[str]) -> Dict[str, float]:
    return {e: (sum(acc[e]) / len(acc[e]) if acc.get(e) else 1.0) for e in edges}


# ------------------------------------------------------------------ hieu chuan nhu cau
def calibrate(observed: Dict[str, str], base_scenario_factory, flows_through: Dict[int, List[str]],
              runner, iters=6, step=1.3, verbose=True):
    """
    Tim he so nhan nhu cau cho tung luong xe nen sao cho muc un tac mo phong khop muc quan sat.
      observed            : {canh: muc}
      flows_through       : {chi so luong: [cac canh no di qua]}
      runner(mult)        : chay mo phong voi he so nhan mult {chi so luong: he so} va tra ve {canh: ti le toc do}
    Thuat toan (khong dao ham): lap, so sanh muc mo phong va quan sat tren cac canh cua moi luong;
    neu mo phong THOANG hon quan sat thi tang luong do, nguoc lai giam.
    """
    mult = {i: 1.0 for i in flows_through}
    hist = []
    for it in range(iters):
        ratio = runner(mult)
        sim_lv = {e: ratio_to_level(ratio[e]) for e in observed}
        agree = sum(sim_lv[e] == observed[e] for e in observed) / len(observed)
        hist.append((dict(mult), agree))
        if verbose:
            print(f"  lan {it}: khop muc = {agree:.0%}", flush=True)
        for i, es in flows_through.items():
            es = [e for e in es if e in observed]
            if not es:
                continue
            d = sum(level_index(observed[e]) - level_index(sim_lv[e]) for e in es) / len(es)
            if d > 0.15: mult[i] *= step
            elif d < -0.15: mult[i] /= step
    ratio = runner(mult)
    sim_lv = {e: ratio_to_level(ratio[e]) for e in observed}
    agree = sum(sim_lv[e] == observed[e] for e in observed) / len(observed)
    hist.append((dict(mult), agree))
    return mult, agree, hist
