#!/usr/bin/env python3
"""
Uu tien tin hieu cho xe cuu thuong / cuu hoa / quan su / cong an bang TraCI - ban cho mang v6.

Khac ban cu (N1..N4):
  * dieu khien MOI nut co den trong mang (doc tu file net), khong con ten nut gan cung.
  * xe uu tien duoc cap lo trinh (route) ngay khi xuat phat (dieu do biet diem den); bo dieu khien
    suy ra cac nut co den sap di qua, ETA tung nut, va cac huong re (linkIndex) can xanh.
  * hang doi (q) chi DO DUOC tai cac nut co camera (--camera-junctions, mac dinh: nut co den dau tien
    tren lo trinh); cac nut khac dung gia dinh --assumed-q.
  * phat hien: --detector sim (ground truth cua TraCI gia lap camera). YOLO11 can camera + ROI cho
    tung nut, chua co video cua mang moi nen chua gan.

Chay: python ev_control_v6.py --cfg demo_v6.sumocfg --net hcm_v6.net.xml --end 400
"""
import argparse, json, math, os, sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional
if "SUMO_HOME" in os.environ:
    sys.path.append(os.path.join(os.environ["SUMO_HOME"], "tools"))
import traci  # noqa: E402

PRIORITY = {"fire_truck": 4, "ambulance": 3, "military": 2, "police": 1}
TYPE_TO_CLASS = {"ev_fire": "fire_truck", "ev_ambulance": "ambulance",
                 "ev_military": "military", "ev_police": "police"}
MIN_GREEN = 6.0; CLEAR_START = 2.0; HEADWAY = 2.0; MARGIN = 3.0; PASS = 5.0; GUARD = 2.0
HOLD_STEP = 3.0; HOLD_HORIZON = 30.0; MAX_HOLD = 60.0; MAX_COMP = 10.0; COMMIT = 8.0
V_MIN = 5.0; EV_VMAX = 16.7; V_FACTOR = 0.85
LOOKAHEAD = 90.0       # chi tao yeu cau cho nut co ETA < chung nay (giay)


# v10: hang doi tinh bang PCU (xe may 0.3, o to 1, buyt / xe tai 2.5) thay vi so xe: 10 xe may khong can 20 s de thoat
PCU = {"motorbike": 0.3, "car": 1.0, "bus": 2.5, "van_truck": 2.5}
_TY = {}


def pcu(vid):
    t = _TY.get(vid)
    if t is None:
        if len(_TY) > 50000:
            _TY.clear()
        t = _TY[vid] = traci.vehicle.getTypeID(vid)
    return PCU.get(t, 1.0)


def clear_time(q: float) -> float:
    """thoi gian (s) de hang doi q PCU truoc xe uu tien thoat qua vach dung"""
    return CLEAR_START + HEADWAY * q


# =============================================================== NET
class Net:
    def __init__(self, path: str):
        root = ET.parse(path).getroot()
        self.edge_len, self.edge_speed, self.edge_to = {}, {}, {}
        for e in root.findall("edge"):
            if e.get("function") == "internal":
                continue
            ln = e.find("lane")
            self.edge_len[e.get("id")] = float(ln.get("length"))
            self.edge_to[e.get("id")] = e.get("to")
            self.edge_speed[e.get("id")] = float(ln.get("speed"))
        self.programs = {t.get("id"): [(float(p.get("duration")), p.get("state"))
                                       for p in t.findall("phase")]
                         for t in root.findall("tlLogic")}
        self.links: Dict[str, Dict] = {}
        for c in root.findall("connection"):
            if c.get("tl"):
                self.links.setdefault(c.get("tl"), {}).setdefault(
                    (c.get("from"), c.get("to")), []).append(int(c.get("linkIndex")))
        self.foes = {j.get("id"): {int(r.get("index")): r.get("foes") for r in j.findall("request")}
                     for j in root.findall("junction")}

    # SUMO ghi chuoi foes theo thu tu dao: bit cho link j nam o vi tri len-1-j
    def foe(self, tl: str, i: int, j: int) -> bool:
        s = self.foes[tl][i]
        return s[len(s) - 1 - j] == "1"

    def conflict(self, tl: str, A, B) -> bool:
        return any(a != b and self.foe(tl, a, b) for a in A for b in B)

    def links_for(self, tl: str, a: str, b: str) -> List[int]:
        return self.links[tl].get((a, b), [])

    def travel(self, edges: List[str]) -> float:
        return sum(self.edge_len[e] / (min(self.edge_speed[e], EV_VMAX) * V_FACTOR) for e in edges)

    def build_state(self, tl: str, targets) -> str:
        """Trang thai den an toan: lay pha co san phu hop nhat, bat xanh cho muc tieu,
        tat moi huong xung dot voi muc tieu. Khong tu che chuoi den tu do."""
        phases = [s for _, s in self.programs[tl] if "y" not in s]
        base = max(phases, key=lambda s: sum(s[t] in "Gg" for t in targets))
        st = list(base)
        for t in targets:
            st[t] = "G"
        for j, c in enumerate(st):
            if c in "Gg" and j not in targets and any(self.foe(tl, j, t) for t in targets):
                st[j] = "r"
        out = "".join(st)
        bad = [(i, j) for i in range(len(out)) for j in range(i + 1, len(out))
               if out[i] == "G" and out[j] == "G" and (self.foe(tl, i, j) or self.foe(tl, j, i))
               and not (i in targets and j in targets and False)]
        assert not bad, f"trang thai xung dot tai {tl}: {bad} {out}"
        return out


# =============================================================== REQUEST / NUT
@dataclass
class Request:
    rid: str
    veh: str
    kind: str
    prio: int
    tl: str
    targets: frozenset
    eta: float
    q: int
    created: float
    branch: Optional[str] = None
    sensor_edge: Optional[str] = None
    served_since: Optional[float] = None
    passed_at: Optional[float] = None
    done: bool = False
    cancelled: bool = False

    @property
    def live(self):
        return not (self.done or self.cancelled)


class JunctionCtl:
    """Dieu khien 1 nut: NORMAL -> (HOLD_SELF | YELLOW -> EMERGENCY) -> RECOVER_Y -> NORMAL"""

    def __init__(self, tl: str, net: Net, log):
        self.tl, self.net, self.log = tl, net, log
        self.phases = net.programs[tl]
        self.yellow = min(d for d, s in self.phases if "y" in s)
        self.reqs: Dict[str, Request] = {}
        self.mode = "NORMAL"
        self.since = 0.0
        self.pending = None
        self.resume_idx = None
        self.began = 0.0
        self.name = tl

    # ---- tien ich
    def add(self, r: Request):
        self.reqs[r.rid] = r

    def live(self):
        return [r for r in self.reqs.values() if r.live]

    def lead(self, r: Request) -> float:
        cut = max(0.0, MIN_GREEN - traci.trafficlight.getSpentDuration(self.tl)) if self.mode == "NORMAL" else 0.0
        return cut + self.yellow + clear_time(r.q) + MARGIN

    def _green_for(self, r: Request) -> bool:
        st = traci.trafficlight.getRedYellowGreenState(self.tl)
        return "y" not in st and all(st[t] in "Gg" for t in r.targets)

    def _due(self, r: Request, now: float) -> bool:
        if r.served_since is not None:
            return True
        if self.mode == "NORMAL" and self._green_for(r):
            # da xanh san: chi can giu neu pha sap het truoc khi xe qua vach
            nxt = traci.trafficlight.getNextSwitch(self.tl)
            return now >= r.eta - HOLD_HORIZON and nxt <= r.eta + PASS + GUARD
        return now >= r.eta - self.lead(r)

    def _next_green(self, idx: int) -> int:
        n = len(self.phases)
        for k in range(1, n + 1):
            j = (idx + k) % n
            if "y" not in self.phases[j][1]:
                return j
        return idx

    def _finish_time(self, r: Request) -> float:
        return max(r.eta, (r.served_since or 0) + clear_time(r.q)) + PASS

    def _pick(self, cands: List[Request], now: float) -> List[Request]:
        """Trong nhung yeu cau xung dot: bac cao di truoc; xe bac thap di truoc neu no
        qua xong truoc khi xe bac cao can nut (quy tac 'du thoi gian')."""
        cands = sorted(cands, key=lambda r: (-r.prio, r.eta))
        best = cands[0]
        for c in cands[1:]:
            if c.prio < best.prio and self.net.conflict(self.tl, c.targets, best.targets):
                if c.eta + PASS + self.yellow + 2 <= best.eta - self.lead(best):
                    best = c
                    break
        group = [best] + [c for c in cands if c is not best
                          and not self.net.conflict(self.tl, c.targets, best.targets)]
        return group

    def _targets(self, rs):
        return frozenset(t for r in rs for t in r.targets)

    # ---- chuyen trang thai an toan (luon qua vang khi bo xanh)
    def _goto(self, new: str, now: float):
        cur = traci.trafficlight.getRedYellowGreenState(self.tl)
        drop = [i for i, (c, n) in enumerate(zip(cur, new)) if c in "Gg" and n not in "Gg"]
        if not drop:
            traci.trafficlight.setRedYellowGreenState(self.tl, new)
            self.mode = "EMERGENCY"
            return
        ystate = "".join("y" if i in drop else (c if c in "Gg" and new[i] in "Gg" else "r")
                         for i, c in enumerate(cur))
        traci.trafficlight.setRedYellowGreenState(self.tl, ystate)
        self.pending, self.mode, self.since = new, "YELLOW", now

    def _restore(self, now: float):
        comp = min(MAX_COMP, now - self.began)
        traci.trafficlight.setProgram(self.tl, "0")
        idx = self.resume_idx if self.resume_idx is not None else 0
        traci.trafficlight.setPhase(self.tl, idx)
        traci.trafficlight.setPhaseDuration(self.tl, self.phases[idx][0] + comp)
        self.log(now, f"{self.name} tra ve chuong trinh, pha {idx} (+{comp:.0f}s bu)")
        self.mode, self.resume_idx = "NORMAL", None

    # ---- vong lap
    def step(self, now: float):
        for r in self.reqs.values():
            if r.live and now > r.eta + 45 and r.served_since is None:
                r.cancelled = True        # yeu cau qua han khong con y nghia
        live = self.live()
        due = [r for r in live if self._due(r, now)]

        if self.mode == "YELLOW":
            if now - self.since >= self.yellow:
                traci.trafficlight.setRedYellowGreenState(self.tl, self.pending)
                self.mode = "EMERGENCY"
            return
        if self.mode == "RECOVER_Y":
            if now - self.since >= self.yellow:
                self._restore(now)
            return

        if self.mode == "NORMAL":
            if not due:
                return
            st = traci.trafficlight.getRedYellowGreenState(self.tl)
            if "y" in st:
                return                          # doi pha vang cua chuong trinh ket thuc
            group = self._pick(due, now)
            tg = self._targets(group)
            for r in group:
                r.served_since = now
            self.began = now
            names = ",".join(f"{r.kind}" for r in group)
            if all(st[t] in "Gg" for t in tg):
                self.mode = "HOLD_SELF"
                traci.trafficlight.setPhaseDuration(self.tl, HOLD_STEP)
                self.log(now, f"{self.name} GIU XANH cho {names} (eta={group[0].eta:.1f})")
                return
            if traci.trafficlight.getSpentDuration(self.tl) < MIN_GREEN:
                for r in group:
                    r.served_since = None
                return                          # cho het xanh toi thieu
            self.resume_idx = self._next_green(traci.trafficlight.getPhase(self.tl))
            self.log(now, f"{self.name} CHUYEN PHA cho {names} (eta={group[0].eta:.1f}, q={group[0].q})")
            self._goto(self.net.build_state(self.tl, tg), now)
            return

        # HOLD_SELF / EMERGENCY
        serving = [r for r in live if r.served_since is not None]
        for r in serving:
            if r.passed_at is not None:
                if now >= r.passed_at + 2.0:
                    r.done = True
            elif r.sensor_edge is None and now >= self._finish_time(r):
                r.done = True
        serving = [r for r in serving if r.live]
        waiting = [r for r in due if r.served_since is None and r.live]

        if now - self.began > MAX_HOLD:
            self.log(now, f"{self.name} qua MAX_HOLD -> nha nut")
            for r in serving + waiting:
                r.cancelled = True
            serving, waiting = [], []

        if serving and waiting:
            tgs = self._targets(serving)
            compat = [w for w in waiting if not self.net.conflict(self.tl, w.targets, tgs)]
            conflicting = [w for w in waiting if w not in compat]
            committed = any(now >= r.eta - COMMIT for r in serving)
            if conflicting and not committed and max(w.prio for w in conflicting) > max(r.prio for r in serving):
                grp = self._pick(conflicting, now)
                for r in serving:
                    r.served_since = None
                for r in grp:
                    r.served_since = now
                self.log(now, f"{self.name} CAT NGANG: {grp[0].kind} (bac {grp[0].prio}) > dang phuc vu")
                self._goto(self.net.build_state(self.tl, self._targets(grp)), now)
                return
            if compat:
                for w in compat:
                    w.served_since = now
                self.log(now, f"{self.name} them xe tuong thich: {[w.kind for w in compat]}")
                self._goto(self.net.build_state(self.tl, self._targets(serving + compat)), now)
                return

        if serving:
            if self.mode == "HOLD_SELF":
                traci.trafficlight.setPhaseDuration(self.tl, HOLD_STEP)
            return

        # khong con xe nao dang phuc vu
        if waiting:
            grp = self._pick(waiting, now)
            for r in grp:
                r.served_since = now
            self.log(now, f"{self.name} phuc vu tiep: {[r.kind for r in grp]}")
            if self.mode == "HOLD_SELF":
                self.mode = "EMERGENCY"
            self._goto(self.net.build_state(self.tl, self._targets(grp)), now)
            return

        if self.mode == "HOLD_SELF":
            self.mode, self.resume_idx = "NORMAL", None
            self.log(now, f"{self.name} nha xanh (chuong trinh tu ket thuc pha)")
        else:
            cur = traci.trafficlight.getRedYellowGreenState(self.tl)
            y = "".join("y" if c in "Gg" else "r" for c in cur)
            traci.trafficlight.setRedYellowGreenState(self.tl, y)
            self.mode, self.since = "RECOVER_Y", now
            self.log(now, f"{self.name} xe da qua -> vang roi tra nut")



# =============================================================== ORCHESTRATOR
@dataclass
class Track:
    tid: str
    kind: str
    prio: int
    reqs: Dict[str, Request] = field(default_factory=dict)
    camera: Optional[str] = None


class Orchestrator:
    def __init__(self, net: Net, camera_junctions=None, assumed_q=4, queue_mode="assumed"):
        # queue_mode: "assumed" = chi do hang doi tai nut camera, nut khac dung assumed_q (v6)
        #             "sim"     = do hang doi tren MOI canh tren lo trinh (gia dinh moi nut co cam bien/camera)
        #             "camera"  = (v10) chi do duoc hang doi tren doan duong ma camera THAT nhin thay truoc vach dung
        #                         (camera/camera_zones_sumo.csv: -E1, E16, E0_1, -E0_1, -E14s1, -E14s2, Enew); con lai assumed_q
        self.net, self.assumed_q, self.queue_mode = net, assumed_q, queue_mode
        self.cam_spans = {}
        if queue_mode == "camera":
            import camera_data, scenarios
            self.cam_spans = camera_data.queue_spans(scenarios.net())
        self.camera_junctions = set(camera_junctions or [])
        self.jc = {tl: JunctionCtl(tl, net, self.log) for tl in net.programs
                   if tl in net.links and any('y' in st for _, st in net.programs[tl])}
        self.tracks: Dict[str, Track] = {}
        self.events: List[str] = []

    def log(self, now, msg):
        line = f"[t={now:6.1f}] {msg}"
        self.events.append(line); print(line)

    def _queue_ahead(self, vid):
        lane = traci.vehicle.getLaneID(vid)
        pos = traci.vehicle.getLanePosition(vid)
        return round(sum(pcu(o) for o in traci.lane.getLastStepVehicleIDs(lane)
                         if o != vid and traci.vehicle.getTypeID(o) not in TYPE_TO_CLASS
                         and traci.vehicle.getLanePosition(o) > pos), 1)

    def _edge_queue(self, e):
        """PCU xe thuong dang cham (<3 m/s) tren canh e (chi trong vung camera neu co span), chia deu cho cac lan"""
        span = self.cam_spans.get(e) if self.queue_mode == "camera" else None
        n = 0.0
        for o in traci.edge.getLastStepVehicleIDs(e):
            if traci.vehicle.getSpeed(o) < 3.0 and traci.vehicle.getTypeID(o) not in TYPE_TO_CLASS:
                if span is None or span[0] <= traci.vehicle.getLanePosition(o) <= span[1]:
                    n += pcu(o)
        return round(n / max(1, traci.edge.getLaneNumber(e)), 1)

    def step(self, now: float):
        live_ids = set(traci.vehicle.getIDList())
        for vid in live_ids:
            ty = traci.vehicle.getTypeID(vid)
            if ty not in TYPE_TO_CLASS:
                continue
            kind = TYPE_TO_CLASS[ty]
            tr = self.tracks.setdefault(vid, Track(vid, kind, PRIORITY[kind]))
            route, idx = traci.vehicle.getRoute(vid), traci.vehicle.getRouteIndex(vid)
            if idx < 0:
                continue
            speed = traci.vehicle.getSpeed(vid)
            cur_lane = traci.vehicle.getLaneID(vid)
            rem = traci.lane.getLength(cur_lane) - traci.vehicle.getLanePosition(vid) if not cur_lane.startswith(":") else 0.0
            # nut dau tien co den tren lo trinh la "camera" mac dinh
            first_tl = None
            dist_t = 0.0                     # quang duong (m) toi vach dung cua canh i
            for i in range(idx, len(route) - 1):
                e, nxt = route[i], route[i + 1]
                dist_t = rem if i == idx else dist_t + self.net.edge_len[e]
                tl = self.net.edge_to[e]
                if tl not in self.jc:
                    continue
                if first_tl is None:
                    first_tl = tl
                    if tr.camera is None:
                        tr.camera = tl if not self.camera_junctions else None
                rq = tr.reqs.get(tl)
                tgt = self.net.links_for(tl, e, nxt)
                if not tgt:
                    continue
                v = max(speed, V_MIN) if i == idx else EV_VMAX * V_FACTOR
                eta = now + (rem / max(speed, V_MIN) if i == idx else
                             rem / max(speed, V_MIN) + sum(self.net.edge_len[x] / (min(self.net.edge_speed[x], EV_VMAX) * V_FACTOR)
                                                           for x in route[idx + 1:i + 1]))
                if eta - now > LOOKAHEAD:
                    break
                measured = (tl in self.camera_junctions) or (tr.camera == tl)
                if self.queue_mode == "sim" or (self.queue_mode == "camera" and e in self.cam_spans):
                    q = self._queue_ahead(vid) if i == idx else self._edge_queue(e)
                    if i == idx and speed < 2:
                        eta += clear_time(q)
                elif i == idx and measured:
                    q = self._queue_ahead(vid)
                    if speed < 2:
                        eta += clear_time(q)
                else:
                    q = self.assumed_q
                if rq is None:
                    rq = Request(f"{vid}@{tl}", vid, kind, PRIORITY[kind], tl, frozenset(tgt), eta, q, created=now)
                    tr.reqs[tl] = rq
                    self.jc[tl].add(rq)
                    self.log(now, f"{vid} ({kind}, bac {PRIORITY[kind]}) -> nut {tl}, ETA {eta - now:.0f}s, q={q}")
                elif rq.live:
                    rq.eta, rq.q = eta, q
            # nut da di qua (canh hien tai da qua canh cua yeu cau)
            for tl, rq in tr.reqs.items():
                if rq.live and rq.passed_at is None:
                    edges_ahead = set(route[idx:])
                    ends = [x for x in route[:idx] if self.net.edge_to.get(x) == tl]
                    if ends:
                        if rq.served_since is None:
                            rq.done = True          # xe da qua nut ma chua can phuc vu: huy yeu cau
                        else:
                            rq.passed_at = now
        for tid, tr in list(self.tracks.items()):
            if tid not in live_ids:
                for rq in tr.reqs.values():
                    if rq.live:
                        rq.done = True
        for jc in self.jc.values():
            jc.step(now)


# =============================================================== MAIN
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default="demo_v6.sumocfg")
    ap.add_argument("--net", default="hcm_v10.net.xml")
    ap.add_argument("--end", type=float, default=400)
    ap.add_argument("--step-length", type=float, default=0.5)
    ap.add_argument("--no-control", action="store_true", help="baseline: chuong trinh den co dinh")
    ap.add_argument("--camera-junctions", default="", help="vd J26,J8: cac nut do duoc hang doi")
    ap.add_argument("--assumed-q", type=int, default=4)
    ap.add_argument("--gui", action="store_true")
    ap.add_argument("--tripinfo", default="tripinfo.xml")
    ap.add_argument("--json", help="ghi tong ket ra file json")
    a = ap.parse_args()
    net = Net(a.net)
    traci.start(["sumo-gui" if a.gui else "sumo", "-c", a.cfg, "--step-length", str(a.step_length),
                 "--no-warnings", "--tripinfo-output", a.tripinfo, "--no-step-log"])
    cams = [c for c in a.camera_junctions.split(",") if c]
    orch = None if a.no_control else Orchestrator(net, cams, a.assumed_q)
    halting_sum, steps = 0, 0
    while traci.simulation.getTime() < a.end:
        traci.simulationStep()
        now = traci.simulation.getTime()
        if orch:
            orch.step(now)
        ids = traci.vehicle.getIDList()
        halting_sum += sum(1 for v in ids if traci.vehicle.getSpeed(v) < 0.1 and traci.vehicle.getTypeID(v) not in TYPE_TO_CLASS)
        steps += 1
    traci.close()
    res = {"mean_halting_other_vehicles": round(halting_sum / max(steps, 1), 2), "ev": {}}
    for t in ET.parse(a.tripinfo).getroot().findall("tripinfo"):
        if t.get("vType") in TYPE_TO_CLASS:
            res["ev"][t.get("id")] = {"kind": TYPE_TO_CLASS[t.get("vType")], "depart": float(t.get("depart")),
                                      "duration": float(t.get("duration")), "waiting": float(t.get("waitingTime")),
                                      "timeLoss": float(t.get("timeLoss"))}
    print(json.dumps(res, indent=1, ensure_ascii=False))
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
