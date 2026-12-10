"""Thu vien kich ban: sinh file .rou.xml cho tung kich ban + seed.

Mot kich ban = nen giao thong (cac luong xe thuong, he so nhan, bien thien theo thoi gian)
             + danh sach xe uu tien (loai, lo trinh, thoi diem TOI nut muc tieu) + su co (xe dung).
Thoi diem xuat phat cua xe uu tien duoc suy tu "toi nut X luc t" (toc do tu do ~ 0.85*16.7 m/s),
nen cac kich ban xung dot (nhieu xe cung toi 1 nut) duoc dat dung gio.
"""
import os, random, math, tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
import sumolib

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.gettempdir()
NET_PATH = os.path.join(HERE, "hcm_v10.net.xml")
_net = None


def net():
    global _net
    if _net is None:
        _net = sumolib.net.readNet(NET_PATH, withInternal=False)
    return _net


KIND_TYPE = {"fire_truck": "ev_fire", "ambulance": "ev_ambulance", "military": "ev_military", "police": "ev_police"}
import demand as DM
# xe thuong (xe may / o to / buyt / xe tai nho + 2 phan bo hon hop) lay tu camera/sumo_vtypes_hcmc.add.xml
VTYPES = DM.vtype_xml() + """
<vType id="ev_fire" vClass="emergency" accel="2.6" decel="4.5" sigma="0.3" length="8" maxSpeed="16.7" color="1,0,0"/>
<vType id="ev_ambulance" vClass="emergency" accel="2.6" decel="4.5" sigma="0.3" length="5.5" maxSpeed="16.7" color="1,1,1"/>
<vType id="ev_military" vClass="emergency" accel="2.6" decel="4.5" sigma="0.3" length="6" maxSpeed="16.7" color="0,0.5,0"/>
<vType id="ev_police" vClass="emergency" accel="2.6" decel="4.5" sigma="0.3" length="5" maxSpeed="16.7" color="1,0.5,0"/>
"""
EV_V = 0.85 * 16.7

# luong xe nen: doc tu base_routes.rou.xml (14 luong thiet ke tay tren mang v6)
BASE_V6 = []
for r in ET.parse(os.path.join(HERE, "base_routes.rou.xml")).getroot().findall("route"):
    if r.get("id").startswith("bg"):
        BASE_V6.append((r.get("id"), r.get("edges").split()))


def _repair(edges):
    """tuyen cua mang v6 -> mang v10: bo E4a/-E4a (J28 va NX1 da gop), bo doan E25 -E25 (khong co ngoai thuc te);
    cho nao hai canh lien tiep khong con noi truc tiep (vd quay dau o nut da tao lai) thi noi bang duong ngan nhat"""
    n = net()
    es = [e for e in edges if e not in ("E4a", "-E4a", "E25", "-E25")]
    es = [e for e in es if n.hasEdge(e)]
    out = [es[0]]
    for b in es[1:]:
        a = out[-1]
        if n.getEdge(b) in n.getEdge(a).getOutgoing():
            out.append(b)
        else:
            p, _ = n.getShortestPath(n.getEdge(a), n.getEdge(b), vClass="passenger")
            if p and len(p) > 1:
                out += [x.getID() for x in p[1:]]
    return out


BASE = [(rid, _repair(e)) for rid, e in BASE_V6]
BASE_RATE = 102.0                       # xe/gio moi luong o he so 1.0 (= 'binh thuong', 14 luong ~1430 xe/h; he so ~1.7 la bao hoa)
GROUP_A = {0, 1, 2, 4, 6, 11, 13}       # cac luong di qua truc E4a (J28...) - dung de tao bat doi xung
GROUP_B = set(range(len(BASE))) - GROUP_A


def path(o, d, via=()):
    n = net(); pts = [o, *via, d]; out = []
    for a, b in zip(pts, pts[1:]):
        p, _ = n.getShortestPath(n.getEdge(a), n.getEdge(b))
        assert p, f"khong co duong {a}->{b}"
        ids = [e.getID() for e in p]
        out += ids if not out else ids[1:]
    return out


def dist_to_junction(route, junction):
    """quang duong tu dau lo trinh toi vach dung cua nut `junction` (m)"""
    n = net(); L = 0.0
    for e in route:
        L += n.getEdge(e).getLength()
        if n.getEdge(e).getToNode().getID() == junction:
            return L
    raise ValueError(f"lo trinh khong qua {junction}")


@dataclass
class EVSpec:
    kind: str
    route: List[str]
    at_junction: str                  # nut moc
    at_time: float                    # thoi diem toi vach dung cua nut moc (khi thong thoang)
    tag: str = ""

    def depart(self):
        return max(0.0, self.at_time - dist_to_junction(self.route, self.at_junction) / EV_V)


@dataclass
class Scenario:
    name: str
    desc: str
    end: float = 600.0
    scale: float = 1.0
    wA: float = 1.0                   # nhan rieng cho nhom luong A / B
    wB: float = 1.0
    profile: Optional[List[Tuple[float, float, float]]] = None   # (t0,t1,nhan)
    evs: List[EVSpec] = field(default_factory=list)
    incident: Optional[Tuple[str, float, float, float]] = None   # (edge, pos, t_start, duration)
    random_evs: int = 0
    flow_end: Optional[float] = None
    train: bool = False
    wflow: Optional[Dict[int, float]] = None      # nhan rieng tung luong (hieu chuan nhu cau)
    od_mode: str = "design"                       # "design": 14 luong thiet ke | "random": diem di/den ngau nhien
                                                  # | "camera": vao/ra o bien mang, luu luong hieu chuan theo camera (demand.py)
                                                  # | "gmaps" (v11): nhu camera nhung luu luong hieu chuan theo camera + muc tac Google Maps
                                                  #   (gmaps/demand_calib_gmaps.json; khung gio chua co du lieu Google thi dung luu luong camera)
    mix: str = "auto"                             # "hcmc": xe may + o to + buyt + xe tai (ti le camera) | "car": chi o to
                                                  # | "auto": hcmc khi od_mode="camera", con lai car
    ev_kinds: Optional[List[str]] = None          # loai xe uu tien duoc phep sinh ngau nhien (None = ca 4 loai)
    ev_window: Optional[Tuple[float, float]] = None   # khoang gio xe uu tien ngau nhien toi nut dau tien
    ev_route_mode: str = "preset"                 # "preset": 6 tuyen thiet ke | "random": tuyen bat ky >=2 nut den
    clock: Optional[str] = None                   # "HH:MM": gio dong ho luc t=0 -> den chay theo lich thuc te (tod_signals.py); None = den netconvert nhu v8
    day: str = "weekday"                          # "weekday" | "weekend" (chi co nghia khi co clock)

    @property
    def vmix(self):
        return self.mix if self.mix in ("hcmc", "car") else ("hcmc" if self.od_mode in ("camera", "gmaps") else "car")

    def demand_period(self, clock=None, day=None):
        """(loai ngay, khung gio) dung cho nhu cau camera: theo gio dong ho cua lan chay, khong co thi 07:30 ngay thuong"""
        import camera_data, tod_signals
        c = clock or self.clock or "07:30"
        return (day or self.day or "weekday"), camera_data.period_of(tod_signals.parse_clock(c))

    def build(self, seed: int, out_dir: str, clock=None, day=None) -> str:
        os.makedirs(out_dir, exist_ok=True)
        rnd = random.Random(seed * 7919 + 13)
        L = ["<routes>", VTYPES]
        prof = self.profile or [(0.0, self.flow_end or self.end - 60, 1.0)]
        import camera_data
        dday, dper = self.demand_period(clock, day)
        vt = "car" if self.vmix == "car" else ("hcmc_mix_night" if dper in camera_data.NIGHT else "hcmc_mix_day")
        lat = ' departPosLat="random"' if self.vmix == "hcmc" else ""
        if self.od_mode in ("camera", "gmaps"):
            R, W = DM.routes(net()), DM.weights(dday, dper, source=self.od_mode)
            for i, (rid, edges) in enumerate(sorted(R.items())):
                w = W.get(rid, 0.0)
                if w <= 0:
                    continue
                L.append(f'<route id="{rid}" edges="{" ".join(edges)}"/>')
                for k, (t0, t1, m) in enumerate(prof):
                    rate = w * self.scale * m
                    if rate <= 0:
                        continue
                    L.append(f'<flow id="c{i}_{k}" type="{vt}" route="{rid}" begin="{t0}" end="{t1}" '
                             f'probability="{min(0.99, rate/3600):.5f}" departLane="best" departSpeed="max"{lat}/>')
        elif self.od_mode == "random":
            ods = _od_pairs()
            wts = [rnd.uniform(0.3, 1.7) for _ in ods]          # moi cap di-den co ty trong ngau nhien
            norm = sum(wts) / len(wts)
            per = BASE_RATE * len(BASE) * self.scale / len(ods)  # tong luu luong giu bang 14 luong thiet ke o cung he so
            for i, od in enumerate(ods):
                L.append(f'<route id="od{i}" edges="{" ".join(od["route"])}"/>')
                for k, (t0, t1, m) in enumerate(prof):
                    rate = per * wts[i] / norm * m
                    if rate <= 0:
                        continue
                    L.append(f'<flow id="o{i}_{k}" type="{vt}" route="od{i}" begin="{t0}" end="{t1}" '
                             f'probability="{min(0.99, rate/3600):.5f}" departLane="best" departSpeed="max"{lat}/>')
        else:
            for i, (rid, edges) in enumerate(BASE):
                L.append(f'<route id="{rid}" edges="{" ".join(edges)}"/>')
                w = self.wA if i in GROUP_A else self.wB
                if self.wflow:
                    w *= self.wflow.get(i, 1.0)
                for k, (t0, t1, m) in enumerate(prof):
                    rate = BASE_RATE * self.scale * w * m
                    if rate <= 0:
                        continue
                    L.append(f'<flow id="f{i}_{k}" type="{vt}" route="{rid}" begin="{t0}" end="{t1}" '
                             f'probability="{min(0.99, rate/3600):.5f}" departLane="best" departSpeed="max"{lat}/>')
        evs = list(self.evs)
        if self.random_evs:
            evs += random_evs(self.random_evs, rnd, self.end, self.ev_kinds, self.ev_window, self.ev_route_mode)
        for j, ev in enumerate(evs):
            rid = f"evr{j}"
            L.append(f'<route id="{rid}" edges="{" ".join(ev.route)}"/>')
            L.append(f'<vehicle id="EV{j}_{ev.kind}{("_" + ev.tag) if ev.tag else ""}" type="{KIND_TYPE[ev.kind]}" route="{rid}" '
                     f'depart="{ev.depart():.2f}" departLane="best" departSpeed="max"/>')
        if self.incident:
            e, pos, t0, dur = self.incident
            ed = net().getEdge(e)
            # xe hong dung o lan ngoai cung ben phai (lane 0) tren canh e
            rt = path(e, e)
            L.append(f'<route id="inc_r" edges="{e}"/>')
            L.append(f'<vehicle id="INCIDENT" type="car" route="inc_r" depart="{max(0.0, t0-5):.1f}" departLane="0" departPos="{pos}" departSpeed="0">'
                     f'<stop lane="{e}_0" endPos="{pos+5}" startPos="{pos}" until="{t0+dur}"/></vehicle>')
        L.append("</routes>")
        p = os.path.join(out_dir, f"{self.name}_s{seed}.rou.xml")
        # sap xep vehicle theo depart (SUMO yeu cau): dua tat ca <vehicle> len theo thu tu
        open(p, "w", encoding="utf-8").write("\n".join(L))
        return _sort_routes(p)


def _sort_routes(p):
    root = ET.parse(p).getroot()
    other = [c for c in root if c.tag not in ("vehicle", "flow")]
    dep = [c for c in root if c.tag in ("vehicle", "flow")]
    dep.sort(key=lambda c: float(c.get("depart") or c.get("begin")))
    new = ET.Element("routes")
    for c in other + dep:
        new.append(c)
    ET.ElementTree(new).write(p)
    return p


# ------------------------------------------------------------------ lo trinh xe uu tien
R = {}
def _routes():
    if R:
        return R
    R["2L"] = path("E41", "E43")                                   # J22,J24
    R["4L"] = path("-E14s2", "E43")                                # C1,J20,J21,J24
    R["4L_b"] = path("-E14s1", "E43")
    R["7L"] = path("E41", "E33")                                   # J22,J13,J8,J29,J26,J27,J31
    R["6L"] = path("E0_0", "E43")                                  # K0,J26,J29,J8,J22,J24
    R["6L_rev"] = path("-E33", "-E0_0")
    # 4 huong vao J26
    R["J26_from_E7"] = path("E41", "E33")                          # vao bang E7
    R["J26_from_m3"] = path("-E14s2", "E33")                       # vao bang -E3
    R["J26_from_E01"] = path("E0_0", "E33")                        # vao bang E0_1
    R["J26_from_E8"] = path("-E16", "-E0_0")                       # vao bang E8
    return R


_OD = []


def _od_pairs():
    """cap (canh vao bien -> canh ra bien) co duong di cho xe con, dai >=400 m; dung cho xe thuong ngau nhien va xe uu tien ngau nhien"""
    if _OD:
        return _OD
    n = net()
    E = n.getEdges()
    src = [e for e in E if len(e.getFromNode().getIncoming()) == 0 or all(x.getFromNode() == e.getToNode() for x in e.getFromNode().getIncoming())]
    dst = [e for e in E if len(e.getToNode().getOutgoing()) == 0 or all(x.getToNode() == e.getFromNode() for x in e.getToNode().getOutgoing())]
    for a in src:
        for b in dst:
            if a.getFromNode() == b.getToNode():
                continue
            p, _ = n.getShortestPath(a, b, vClass="passenger")
            if not p:
                continue
            ln = sum(x.getLength() for x in p)
            tl = [x.getToNode().getID() for x in p if x.getToNode().getType() == "traffic_light"]
            if ln >= 400:
                _OD.append(dict(o=a.getID(), d=b.getID(), route=[x.getID() for x in p], length=ln, tl=tl))
    return _OD


def random_evs(k, rnd, end, kinds=None, window=None, route_mode="preset"):
    kinds = [x for x in (kinds or list(KIND_TYPE)) if x in KIND_TYPE] or list(KIND_TYPE)
    lo0, hi0 = window or (120.0, end - 200.0)
    out = []
    if route_mode == "random":
        pool = [o for o in _od_pairs() if len(o["tl"]) >= 2]
        for i in range(k):
            od = rnd.choice(pool)
            lead = dist_to_junction(od["route"], od["tl"][0]) / EV_V          # thoi gian toi nut den dau tien (khi thong thoang)
            rest = (od["length"] - dist_to_junction(od["route"], od["tl"][0])) / EV_V
            lo = max(lo0, lead + 5.0)
            hi = max(lo, min(hi0, end - 25.0 - rest))
            out.append(EVSpec(rnd.choice(kinds), od["route"], od["tl"][0], rnd.uniform(lo, hi), tag=f"r{i}"))
        return out
    r = _routes()
    keys = ["2L", "4L", "4L_b", "7L", "6L", "6L_rev"]
    for i in range(k):
        key = rnd.choice(keys); route = r[key]
        tl = [net().getEdge(e).getToNode().getID() for e in route if net().getEdge(e).getToNode().getID().startswith(("J", "C", "K"))]
        mid = tl[min(1, len(tl) - 1)]
        out.append(EVSpec(rnd.choice(kinds), route, mid, rnd.uniform(lo0, max(lo0, hi0)), tag=key))
    return out


# ------------------------------------------------------------------ kich ban tu do (tao tu cac tuy chon tren GUI)
CUSTOM_DEFAULT = dict(end=600, density=1.0, pattern="const", od_mode="camera", mix="hcmc", asym="none", n_ev=2,
                      kinds=list(KIND_TYPE), ev_route="preset", ev_from=90, ev_to=None)
DENSITY_MAX = 3.0


def clean_custom(c):
    """rang buoc cac tuy chon ve khoang an toan; tra ve dict day du"""
    d = dict(CUSTOM_DEFAULT); d.update({k: v for k, v in (c or {}).items() if k in CUSTOM_DEFAULT})
    d["end"] = int(min(1800, max(300, float(d["end"]))))
    d["density"] = round(min(DENSITY_MAX, max(0.1, float(d["density"]))), 2)
    d["pattern"] = d["pattern"] if d["pattern"] in ("const", "surge") else "const"
    d["od_mode"] = d["od_mode"] if d["od_mode"] in ("camera", "gmaps", "design", "random") else "camera"
    d["mix"] = d["mix"] if d["mix"] in ("hcmc", "car") else "hcmc"
    d["asym"] = d["asym"] if d["asym"] in ("none", "A", "B") else "none"
    d["n_ev"] = int(min(20, max(0, float(d["n_ev"]))))
    d["kinds"] = [k for k in d["kinds"] if k in KIND_TYPE] or list(KIND_TYPE)
    d["ev_route"] = d["ev_route"] if d["ev_route"] in ("preset", "random") else "preset"
    d["ev_from"] = int(min(d["end"] - 120, max(30, float(d["ev_from"]))))
    d["ev_to"] = int(min(d["end"] - 60, max(d["ev_from"] + 10, float(d["ev_to"] if d["ev_to"] is not None else d["end"] - 150))))
    return d


def custom_scenario(c) -> "Scenario":
    c = clean_custom(c)
    end = float(c["end"])
    prof = None
    if c["pattern"] == "surge":      # 0.5 -> 1.5 -> 0.5 (moi pha 1/3 thoi luong), giong s13
        a, b, f = end / 3, 2 * end / 3, end - 60
        prof = [(0, a, 0.5), (a, b, 1.5), (b, f, 0.5)]
    wA, wB = {"none": (1.0, 1.0), "A": (1.6, 0.6), "B": (0.6, 1.6)}[c["asym"]]
    dem = {"camera": "luu luong theo camera that (x1.0 = muc do duoc)",
           "gmaps": "luu luong theo camera + Google Maps (x1.0 = muc hieu chuan)", "random": "xe thuong ngau nhien diem di-den",
           "design": f"14 luong thiet ke (~{round(len(BASE) * BASE_RATE * c['density'])} xe/gio)"}[c["od_mode"]]
    desc = (f"Tu do: {c['end']} s, mat do x{c['density']}, {dem}, "
            f"{'xe may + o to + buyt + xe tai' if c['mix'] == 'hcmc' else 'chi o to'}, {c['n_ev']} xe uu tien ngau nhien")
    return Scenario("custom", desc, end=end, scale=c["density"], wA=wA, wB=wB, profile=prof, random_evs=c["n_ev"],
                    od_mode=c["od_mode"], mix=c["mix"], ev_kinds=c["kinds"], ev_window=(float(c["ev_from"]), float(c["ev_to"])),
                    ev_route_mode=c["ev_route"])


def resolve(name, custom=None):
    """ten kich ban -> Scenario (name == 'custom' thi tao tu `custom`)"""
    return custom_scenario(custom) if name == "custom" else library()[name]


def library() -> Dict[str, Scenario]:
    r = _routes()
    S: Dict[str, Scenario] = {}

    def add(s):
        S[s.name] = s
        return s

    add(Scenario("s01_hai_den", "1 xe cuu thuong qua 2 nut den lien tiep (J22->J24), giao thong binh thuong", end=500,
                 evs=[EVSpec("ambulance", r["2L"], "J22", 200)]))
    add(Scenario("s02_bon_den_dong", "1 xe cuu hoa qua 4 nut den (C1,J20,J21,J24), giao thong dong (x1.4)", end=550, scale=1.4,
                 evs=[EVSpec("fire_truck", r["4L"], "C1", 200)]))
    add(Scenario("s03_bay_den", "1 xe cuu thuong chay xuyen 7 nut den lien tiep, giao thong binh thuong", end=650,
                 evs=[EVSpec("ambulance", r["7L"], "J22", 180)]))
    add(Scenario("s04_bon_loai_J26", "4 xe uu tien KHAC LOAI cung toi nut 4 huong J26 trong ~6s (cuu hoa>cuu thuong>quan su>cong an)", end=500,
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 250, "E7"),
                      EVSpec("military", r["J26_from_m3"], "J26", 252, "m3"),
                      EVSpec("ambulance", r["J26_from_E01"], "J26", 254, "E01"),
                      EVSpec("fire_truck", r["J26_from_E8"], "J26", 256, "E8")]))
    add(Scenario("s05_hai_xe_doi_dau", "2 xe uu tien cung toi J26, HAI HUONG KHONG XUNG DOT -> nen cho di cung luc", end=450,
                 evs=[EVSpec("ambulance", r["J26_from_E7"], "J26", 250, "E7"),
                      EVSpec("ambulance", r["J26_from_E01"], "J26", 250, "E01")]))
    add(Scenario("s06_doan_xe", "doan 3 xe cuu thuong cach nhau 8s tren tuyen 4 den", end=550,
                 evs=[EVSpec("ambulance", r["4L"], "C1", 200 + 8 * i, f"c{i}") for i in range(3)]))
    add(Scenario("s07_ket_xe", "xe cuu hoa vao huong dang un tac nang (nhom A x1.6, nhom B x0.8), tuyen 2 den", end=600, scale=1.0, wA=1.6, wB=0.8,
                 evs=[EVSpec("fire_truck", r["J26_from_m3"], "J25", 300)]))
    add(Scenario("s08_cao_den_thap", "cong an toi truoc, cuu hoa toi sau 5s tu huong khac tai J26 -> cuu hoa phai uu tien", end=450,
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 250, "E7"),
                      EVSpec("fire_truck", r["J26_from_m3"], "J26", 255, "m3")]))
    add(Scenario("s09_thap_truoc_du_gio", "cong an toi truoc cuu hoa 25s -> cong an qua xong duoc roi moi nhuong", end=450,
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 230, "E7"),
                      EVSpec("fire_truck", r["J26_from_m3"], "J26", 255, "m3")]))
    add(Scenario("s10_su_co", "xe hong chan lan ngoai cung tren E4b 150s, cuu hoa phai di qua tuyen do", end=600, scale=1.0,
                 incident=("E4b", 60.0, 120.0, 150.0),
                 evs=[EVSpec("fire_truck", r["J26_from_m3"], "J25", 220)]))
    add(Scenario("s11_gio_cao_diem", "KHONG xe uu tien: nhom A x1.8, nhom B x0.5 (bat doi xung) 900s", end=900, scale=1.0, wA=1.8, wB=0.5))
    add(Scenario("s12_thap_diem", "KHONG xe uu tien: luu luong thap x0.4", end=600, scale=0.4))
    add(Scenario("s13_dot_bien", "KHONG xe uu tien: nhu cau tang tu x0.5 len x1.5 roi ha ve x0.5 (900s)", end=900, scale=1.0,
                 profile=[(0, 250, 0.5), (250, 550, 1.5), (550, 840, 0.5)]))
    add(Scenario("s14_gio_cao_diem_co_xe", "gio cao diem x1.3 + 6 xe uu tien ngau nhien trong 900s", end=900, scale=1.3, random_evs=6))
    # ---- v10: kich ban co GIO DONG HO + LUU LUONG CAMERA THAT (x1.0 = muc do duoc cua khung gio do) + xe may
    #      den chay theo lich suy tu signal_timing.csv (tod_signals.py), luu luong theo camera/demand_calib.json
    C = dict(od_mode="camera", mix="hcmc")
    add(Scenario("s15_dem_0h30", "CAMERA 00:30 ngay thuong (khuya: K0/J8 48 s, cum trung tam 60 s), luu luong that, cuu thuong xuyen 6 den tu K0",
                 end=600, clock="00:30", evs=[EVSpec("ambulance", r["6L"], "K0", 200)], **C))
    add(Scenario("s16_sang_som_doi_ke_hoach", "CAMERA 05:52->06:07: luc 06:00 den doi ke hoach giua kich ban (K0/J8 48->81 s, cum trung tam 60->84 s); cuu hoa qua 6 den luc ~06:01",
                 end=900, clock="05:52", evs=[EVSpec("fire_truck", r["6L"], "K0", 540)], **C))
    add(Scenario("s17_cao_diem_sang_7h30", "CAMERA 07:30 ngay thuong (cao diem sang, K0/J8 81 s), luu luong that, cuu hoa qua 4 den + cuu thuong tu K0",
                 end=700, clock="07:30", evs=[EVSpec("fire_truck", r["4L"], "C1", 220), EVSpec("ambulance", r["6L"], "K0", 380)], **C))
    add(Scenario("s18_toi_cuoi_tuan_21h", "CAMERA 21:00 cuoi tuan (K0 57 s, J8 60 s), luu luong that, cong an + cuu thuong toi J26 cach nhau 6 s",
                 end=600, clock="21:00", day="weekend",
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 250, "E7"), EVSpec("ambulance", r["J26_from_E01"], "J26", 256, "E01")], **C))
    add(Scenario("s19_cao_diem_chieu_18h", "CAMERA 18:00 ngay thuong (cao diem chieu, J8 78 s), cong an toi J26 truoc, cuu hoa toi sau 5 s tu huong khac + cuu thuong qua C1",
                 end=700, clock="18:00",
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 250, "E7"), EVSpec("fire_truck", r["J26_from_m3"], "J26", 255, "m3"),
                      EVSpec("ambulance", r["4L"], "C1", 330)], **C))
    add(Scenario("s20_dong_hon_that_x1_5", "CAMERA 08:00 ngay thuong, luu luong x1.5 muc do duoc (dong hon that) + 6 xe uu tien ngau nhien",
                 end=900, clock="08:00", scale=1.5, random_evs=6, **C))
    # ---- v11: luu luong hieu chuan theo camera + MUC TAC GOOGLE MAPS (gmaps/demand_calib_gmaps.json)
    G = dict(od_mode="gmaps", mix="hcmc")
    add(Scenario("s21_gmaps_tan_tam_18h", "GOOGLE+CAMERA 18:00 ngay thuong (Google: tac nang NTMK, Hai Ba Trung, Pasteur), giong s19: cong an + cuu hoa toi J26 cach 5 s + cuu thuong qua C1",
                 end=700, clock="18:00",
                 evs=[EVSpec("police", r["J26_from_E7"], "J26", 250, "E7"), EVSpec("fire_truck", r["J26_from_m3"], "J26", 255, "m3"),
                      EVSpec("ambulance", r["4L"], "C1", 330)], **G))
    add(Scenario("s22_gmaps_trua_12h30", "GOOGLE+CAMERA 12:30 ngay thuong, cuu thuong xuyen 6 den tu K0 + 3 xe uu tien ngau nhien",
                 end=700, clock="12:30", evs=[EVSpec("ambulance", r["6L"], "K0", 200)], random_evs=3, **G))
    add(Scenario("s23_gmaps_toi_21h", "GOOGLE+CAMERA 21:00 ngay thuong (Google: gan nhu thong thoang), cuu hoa qua 4 den",
                 end=600, clock="21:00", evs=[EVSpec("fire_truck", r["4L"], "C1", 200)], **G))
    return S


def training_scenario(seed, demand="camera"):
    """kich ban huan luyen RL, KHONG xe uu tien.
    demand="camera" (v10): luu luong camera cua mot gio ngau nhien trong ngay (den theo gio cung gio do), xe may + o to,
    he so x0.6..x1.6 thay doi theo doan.  demand="design": nhu v6-v9."""
    rnd = random.Random(seed)
    if demand == "camera":
        hour = rnd.choice([0, 6, 7, 8, 11, 12, 15, 17, 18, 21])
        prof, t = [], 0.0
        while t < 600:
            d = rnd.choice([150, 200, 300]); prof.append((t, min(600, t + d), rnd.choice([0.6, 0.8, 1.0, 1.3, 1.6]))); t += d
        return Scenario("train", "train", end=600, od_mode="camera", mix="hcmc", profile=prof, train=True,
                        clock=f"{hour:02d}:{rnd.choice([0, 15, 30, 45]):02d}", day=rnd.choice(["weekday", "weekday", "weekend"]))
    prof = []
    t = 0.0
    while t < 600:
        d = rnd.choice([150, 200, 300]); prof.append((t, min(600, t + d), rnd.choice([0.3, 0.6, 1.0, 1.4, 1.8]))); t += d
    return Scenario(f"train", "train", end=600, scale=1.0, wA=rnd.choice([0.5, 1.0, 1.6]), wB=rnd.choice([0.5, 1.0, 1.6]), profile=prof, train=True)
