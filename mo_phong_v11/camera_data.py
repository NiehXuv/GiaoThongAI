#!/usr/bin/env python3
"""
Noi camera that voi mo phong (goi camera/ cua CAP-08, NTK 17/11).

  * vung camera  : camera/camera_zones_sumo.csv  (17 vung, moi vung = mot doan met tren mot canh SUMO)
  * detector     : dat lai cac detector cua camera/camera_detectors.add.xml len mang hien tai (hcm_v10).
                   Mang v10 khac v6 vai met o mot so canh (K0 rong hon, J10 khong con E25) nen vung "truoc nut"
                   duoc neo vao CUOI canh, vung "sau nut" neo vao DAU canh -> van la cung doan duong camera nhin.
  * so do that   : camera/density_by_period.csv  (PCU trung binh trong vung, theo loai ngay + khung gio)
  * so sanh      : ZoneMeter dem PCU trong vung moi buoc mo phong -> bang mo phong / do that.

PCU (nhu nhom du lieu): xe may 0.3, o to 1, buyt / xe tai 2.5.
So do that la MUC TOI THIEU (detector bo sot xe may), nen so PCU it bi anh huong hon so xe.
"""
import csv, math, os
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CAM = os.path.join(HERE, "camera")
ZONES_CSV = os.path.join(CAM, "camera_zones_sumo.csv")
DET_V6 = os.path.join(CAM, "camera_detectors.add.xml")
DENSITY_CSV = os.path.join(CAM, "density_by_period.csv")
PCU = {"motorbike": 0.3, "car": 1.0, "bus": 2.5, "van_truck": 2.5}
DAYS = ("weekday", "weekend")
PERIODS = ("early_morning", "morning", "noon", "afternoon", "dusk", "night", "midnight")
PERIOD_VI = {"early_morning": "sáng sớm", "morning": "cao điểm sáng", "noon": "trưa", "afternoon": "chiều",
             "dusk": "cao điểm chiều", "night": "tối", "midnight": "khuya"}
# gio -> khung gio co so do (gio khong thuoc khung nao lay khung gan nhat)
HOUR_PERIOD = {0: "midnight", 1: "midnight", 2: "midnight", 3: "midnight", 4: "early_morning", 5: "early_morning",
               6: "early_morning", 7: "morning", 8: "morning", 9: "morning", 10: "noon", 11: "noon", 12: "noon",
               13: "noon", 14: "afternoon", 15: "afternoon", 16: "afternoon", 17: "dusk", 18: "dusk", 19: "dusk",
               20: "night", 21: "night", 22: "night", 23: "midnight"}
NIGHT = {"midnight", "early_morning", "night"}       # dung ti le xe ban dem (xe may 37 %, o to 55 %)


def period_of(minute):
    return HOUR_PERIOD[int(minute // 60) % 24]


def zones():
    """-> list dict: camera, camera_id, zone, edges [(edge, detectors...)], role, length"""
    out = []
    for z in csv.DictReader(open(ZONES_CSV, encoding="utf-8-sig")):
        if not z["detectors"]:
            continue                                   # vung dem trong nut (J3, J13): khong co detector
        out.append(dict(camera=z["camera"], camera_id=z["camera_id"], zone=z["zone"], role=z["role"],
                        edge=z["edge"].split(" +")[0].strip(), dets=z["detectors"].split(),
                        length=float(z["zone_length_m"]), edge_len_v6=float(z["edge_length_m"])))
    return out


def zone_edges(z):
    """cac canh ma detector cua vung nam tren"""
    return sorted({d["lane"].rsplit("_", 1)[0] for d in _v6_dets().values() if d["id"] in z["dets"]})


_V6 = None


def _v6_dets():
    global _V6
    if _V6 is None:
        _V6 = {d.get("id"): dict(d.attrib) for d in ET.parse(DET_V6).getroot()}
    return _V6


def write_detectors(net, out_path, period=60):
    """viet file detector cho mang `net` (sumolib) vao out_path; tra ve {det_id: (camera_id, zone)}"""
    v6 = _v6_dets()
    L = ['<additional>']
    owner = {}
    out_dir = os.path.dirname(os.path.abspath(out_path))
    for z in zones():
        anchor_end = "before" in z["role"]
        for did in z["dets"]:
            d = v6[did]
            lane = d["lane"]; edge = lane.rsplit("_", 1)[0]
            ln = net.getLane(lane).getLength()
            a, b = float(d["pos"]), float(d["endPos"])
            if anchor_end and edge == z["edge"]:
                a, b = ln - (z["edge_len_v6"] - a), ln - (z["edge_len_v6"] - b)
            a, b = max(0.0, min(a, ln - 1.0)), max(0.0, min(b, ln))
            L.append(f'    <laneAreaDetector id="{did}" lane="{lane}" pos="{a:.2f}" endPos="{b:.2f}" period="{period}" '
                     f'file="{os.path.join(out_dir, "camera_detectors_out.xml")}"/>')
            owner[did] = (z["camera_id"], z["zone"])
    L.append("</additional>")
    open(out_path, "w", encoding="utf-8").write("\n".join(L))
    return owner


_DENS = None


def targets(day, period):
    """so do that: {(camera_id, zone): dict(pcu, veh, pcu_km, pictures)}"""
    global _DENS
    if _DENS is None:
        _DENS = list(csv.DictReader(open(DENSITY_CSV, encoding="utf-8-sig")))
    out = {}
    for r in _DENS:
        if r["zone"] and r["day_type"] == day and r["period"] == period:
            out[(r["camera"], r["zone"])] = dict(pcu=float(r["pcu_mean"]), veh=float(r["vehicles_mean"]),
                                                 pcu_km=float(r["pcu_per_km_mean"] or 0), pictures=int(r["pictures"]))
    return out


class ZoneMeter:
    """goi moi buoc: cong PCU cua xe dang o trong tung vung camera (bo qua xe uu tien), sau `warmup` giay"""

    def __init__(self, owner, warmup=300.0, every=1.0):
        self.owner, self.warmup, self.every = owner, warmup, every
        self.acc, self.n, self._next = {}, 0, warmup
        self._ty = {}

    def _pcu(self, traci, v):
        t = self._ty.get(v)
        if t is None:
            t = self._ty[v] = traci.vehicle.getTypeID(v)
        return PCU.get(t, 0.0 if t.startswith("ev_") else 1.0)

    def __call__(self, traci, now):
        if now + 1e-9 < self._next:
            return
        self._next = now + self.every
        self.n += 1
        for did, key in self.owner.items():
            p = sum(self._pcu(traci, v) for v in traci.lanearea.getLastStepVehicleIDs(did))
            self.acc[key] = self.acc.get(key, 0.0) + p

    def means(self):
        return {k: v / max(self.n, 1) for k, v in self.acc.items()}

    def compare(self, day, period, names=None):
        """-> list dict (camera, zone, do that, mo phong, ti le) + tong; None neu chua do"""
        if not self.n:
            return None
        tg, sim = targets(day, period), self.means()
        rows = []
        for z in zones():
            k = (z["camera_id"], z["zone"])
            if k in tg:
                rows.append(dict(camera=z["camera"], zone=z["zone"], role=z["role"].split(" (")[0],
                                 real=round(tg[k]["pcu"], 2), sim=round(sim.get(k, 0.0), 2)))
        tr, ts = sum(r["real"] for r in rows), sum(r["sim"] for r in rows)
        logs = [math.log(max(r["sim"], 0.05) / max(r["real"], 0.05)) for r in rows]
        return dict(day=day, period=period, rows=rows, total_real=round(tr, 1), total_sim=round(ts, 1),
                    geo_ratio=round(math.exp(sum(logs) / len(logs)), 2) if logs else None,
                    within_50pct=sum(1 for x in logs if abs(x) <= math.log(1.5)), n=len(rows))


def fmt_compare(c):
    if not c:
        return "(chưa đủ thời gian đo)"
    L = [f"So với camera thật ({'ngày thường' if c['day'] == 'weekday' else 'cuối tuần'}, {PERIOD_VI[c['period']]}) — PCU trung bình trong vùng:",
         f"  {'camera':10s}{'vùng':8s}{'thật':>7s}{'mô phỏng':>10s}"]
    for r in c["rows"]:
        L.append(f"  {r['camera']:10s}{r['zone']:8s}{r['real']:7.1f}{r['sim']:10.1f}")
    L.append(f"  tổng {c['total_real']} / {c['total_sim']} · {c['within_50pct']}/{c['n']} vùng lệch trong ±50 % · tỉ lệ TB nhân {c['geo_ratio']}")
    return "\n".join(L)


def queue_spans(net):
    """{canh: (tu met, den met)} cua cac vung camera HANG CHO truoc vach dung tren mang `net` (dung cho lop uu tien ev=3)"""
    v6 = _v6_dets(); out = {}
    for z in zones():
        if "before" not in z["role"]:
            continue
        for did in z["dets"]:
            d = v6[did]; edge = d["lane"].rsplit("_", 1)[0]
            if edge != z["edge"]:
                continue
            ln = net.getEdge(edge).getLength()
            a = max(0.0, ln - (z["edge_len_v6"] - float(d["pos"])))
            out[edge] = (min(out.get(edge, (a, ln))[0], a), ln)
    return out
