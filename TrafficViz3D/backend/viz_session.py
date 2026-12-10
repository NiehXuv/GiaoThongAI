"""VizSession: extends monitor.Session with TraCI vehicle/signal subscriptions and SSE frame streaming."""
import argparse
import dataclasses
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
VIZ_ROOT = os.path.dirname(HERE)
PROJECT_ROOT = os.path.dirname(VIZ_ROOT)
SIM_DIR = os.path.join(PROJECT_ROOT, "mo_phong_v11")
if VIZ_ROOT not in sys.path:
    sys.path.insert(0, VIZ_ROOT)
if SIM_DIR not in sys.path:
    sys.path.insert(0, SIM_DIR)

import traci
import traci.constants as tc
import ev_layer
import monitor
import run
import scenarios as SC
import tod_signals
from backend.network_export import get_network_data

MAX_TRAFFIC_SCALE = 5.0


def clamp_traffic_scale(val, lo=0.1, hi=MAX_TRAFFIC_SCALE):
    try:
        return round(min(hi, max(lo, float(val))), 2)
    except (TypeError, ValueError):
        return 1.0


def resolve_scaled_scenario(scenario_name, custom=None, traffic_scale=1.0):
    """Resolve a preset or custom scenario with extended vehicle density up to x5.0 without altering mo_phong_v11."""
    ts = clamp_traffic_scale(traffic_scale, 0.1, MAX_TRAFFIC_SCALE)
    if scenario_name == "custom":
        clean_c = SC.clean_custom(custom)
        raw_den = clamp_traffic_scale((custom or {}).get("density", clean_c["density"]), 0.1, MAX_TRAFFIC_SCALE)
        base_scn = SC.custom_scenario(clean_c)
        if raw_den == base_scn.scale:
            return base_scn
        desc = re.sub(r"mat do x[\d.]+", f"mat do x{raw_den:g}", base_scn.desc)
        return dataclasses.replace(base_scn, scale=raw_den, desc=desc)
    base_scn = SC.resolve(scenario_name, None)
    if abs(ts - 1.0) < 1e-6:
        return base_scn
    return dataclasses.replace(
        base_scn,
        scale=round(base_scn.scale * ts, 3),
        desc=f"{base_scn.desc} [Mật độ ×{ts:g}]",
    )

VTYPE_LIST = [
    "motorbike",
    "car",
    "bus",
    "van_truck",
    "ev_fire",
    "ev_ambulance",
    "ev_military",
    "ev_police",
]
VTYPE_INDEX = {name: idx for idx, name in enumerate(VTYPE_LIST)}
SUB_VARS = (
    tc.VAR_POSITION,
    tc.VAR_ANGLE,
    tc.VAR_SPEED,
    tc.VAR_TYPE,
    tc.VAR_ROAD_ID,
    tc.VAR_ROUTE_INDEX,
)


class VizSession(monitor.Session):
    """Non-intrusive subclass of monitor.Session that broadcasts real-time 3D frames via SSE."""

    def __init__(self, p):
        self.traffic_scale = clamp_traffic_scale(p.get("traffic_scale", 1.0))
        self._raw_custom = dict(p["custom"]) if (p.get("scenario") == "custom" and isinstance(p.get("custom"), dict)) else None
        super().__init__(p)
        if self.custom is not None and self._raw_custom is not None and "density" in self._raw_custom:
            self.custom["density"] = clamp_traffic_scale(self._raw_custom["density"])
        self.scn = resolve_scaled_scenario(p["scenario"], self.custom, self.traffic_scale)
        self.t_end = self.scn.end

        net = get_network_data()
        self._cx = net["bounds"]["cx"]
        self._cy = net["bounds"]["cy"]
        self._edge_speeds = {e["id"]: e["speed"] for e in net["edges"]}
        self._tl_ids = [t["id"] for t in net["trafficLights"]]

        self._sub_lock = threading.Lock()
        self._subscribers = []
        self._subscribed_vehs = set()
        self._ev_routes = {}
        self._step_idx = 0
        self._last_frame = None

    def _baseline(self):
        needs_custom_scale = abs(self.traffic_scale - 1.0) > 1e-4 or (
            self.custom is not None and float(self.custom.get("density", 1.0)) > 3.0
        )
        if not needs_custom_scale:
            return super()._baseline()

        b = self.p.get("baseline", "none")
        if b == "none":
            self.log("INFO", 0, "Không có baseline để so sánh.")
            return
        algo, ev = b.split(":")
        ev = int(ev)
        cj = json.dumps(self.custom, sort_keys=True) if self.custom else ""
        tk = f"{self.tod}|{os.path.getmtime(tod_signals.CSV_PATH)}|{os.path.getmtime(tod_signals.MAP_PATH)}"
        rl_pt = os.path.join(SIM_DIR, "rl_model.pt")
        rl_mt = os.path.getmtime(rl_pt) if (algo == "rl" and os.path.exists(rl_pt)) else 0
        key = hashlib.md5(
            f"{tk}|{self.p['scenario']}{cj}|ts={self.traffic_scale}|{algo}|{ev}|{self.p['seed']}|{rl_mt}".encode()
        ).hexdigest()[:12]
        os.makedirs(monitor.CACHE, exist_ok=True)
        path = os.path.join(monitor.CACHE, f"base_viz_{key}.json")
        if not os.path.exists(path):
            self.phase = "baseline"
            self.log("INFO", 0, f"Đang chạy baseline ({algo}, ưu tiên={ev}, ×{self.traffic_scale:g}) không giao diện...")
            cmd = [
                sys.executable,
                "-m",
                "backend.viz_session",
                "--record",
                "--scenario",
                self.p["scenario"],
                "--algo",
                algo,
                "--ev",
                str(ev),
                "--seed",
                str(self.p["seed"]),
                "--out",
                path,
                "--tod-mode",
                self.p.get("tod_mode", "scenario"),
                "--clock",
                self.p.get("clock") or "07:30",
                "--day",
                self.p.get("day") or "weekday",
                "--traffic-scale",
                str(self.traffic_scale),
            ]
            if self.custom:
                cpath = path + ".custom.json"
                json.dump(self.custom, open(cpath, "w", encoding="utf-8"))
                cmd += ["--custom", cpath]
            r = subprocess.run(cmd, cwd=VIZ_ROOT, capture_output=True, text=True, timeout=600)
            if r.returncode != 0 or not os.path.exists(path):
                raise RuntimeError("Baseline lỗi: " + (r.stderr or r.stdout)[-600:])
        self.base_rec = json.load(open(path, encoding="utf-8"))
        self.log(
            "INFO",
            0,
            f"Baseline sẵn sàng ({algo}, ưu tiên={ev}, ×{self.traffic_scale:g}); xe ưu tiên: {len(self.base_rec['ev'])}.",
        )

    def add_subscriber(self):
        q = queue.Queue(maxsize=4)
        with self._sub_lock:
            self._subscribers.append(q)
            last = self._last_frame
        if last is not None:
            try:
                q.put_nowait(last)
            except queue.Full:
                pass
        return q

    def remove_subscriber(self, q):
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, payload):
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._sub_lock:
            if payload.get("type") == "frame":
                self._last_frame = raw
            subs = list(self._subscribers)
        for q in subs:
            if q.full():
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
            try:
                q.put_nowait(raw)
            except queue.Full:
                pass

    def _main(self):
        try:
            super()._main()
        finally:
            self._broadcast({
                "type": "status",
                "phase": self.phase,
                "t": self.rec.last_t if self.rec else 0.0,
                "error": self.error,
            })

    def command(self, cmd, **kw):
        super().command(cmd, **kw)
        if cmd in ("pause", "resume", "stop"):
            self._broadcast({
                "type": "status",
                "phase": "paused" if cmd == "pause" else ("stopped" if cmd == "stop" else "running"),
                "t": self.rec.last_t if self.rec else 0.0,
            })

    def _hook(self, base, now):
        self._capture_and_emit(now)
        super()._hook(base, now)

    def _capture_and_emit(self, now):
        self._step_idx += 1
        ids = traci.vehicle.getIDList()
        id_set = set(ids)

        # Subscribe newly entered vehicles; prune departed ones
        self._subscribed_vehs &= id_set
        for vid in ids:
            if vid not in self._subscribed_vehs:
                try:
                    traci.vehicle.subscribe(vid, SUB_VARS)
                    self._subscribed_vehs.add(vid)
                except traci.TraCIException:
                    pass

        sub_res = traci.vehicle.getAllSubscriptionResults() or {}
        cx, cy = self._cx, self._cy

        vehs = []
        evs = []
        edge_acc = {}

        for vid in ids:
            r = sub_res.get(vid)
            if not r:
                continue
            pos = r.get(tc.VAR_POSITION)
            if not pos:
                continue
            x3 = round(pos[0] - cx, 2)
            z3 = round(-(pos[1] - cy), 2)
            ang = round(r.get(tc.VAR_ANGLE, 0.0), 1)
            spd = round(r.get(tc.VAR_SPEED, 0.0), 1)
            vtype = r.get(tc.VAR_TYPE, "car")
            tidx = VTYPE_INDEX.get(vtype, 1)
            road = r.get(tc.VAR_ROAD_ID, "")

            vehs.append([vid, tidx, x3, z3, ang, spd])

            if vid.startswith("EV"):
                if vid not in self._ev_routes:
                    try:
                        self._ev_routes[vid] = list(traci.vehicle.getRoute(vid))
                    except traci.TraCIException:
                        self._ev_routes[vid] = []
                nt = None
                try:
                    tls_list = traci.vehicle.getNextTLS(vid)
                    if tls_list:
                        nt = [tls_list[0][0], round(tls_list[0][2], 0), tls_list[0][3]]
                except traci.TraCIException:
                    pass
                evs.append({
                    "id": vid,
                    "kind": ev_layer.TYPE_TO_CLASS.get(vtype, "ambulance"),
                    "prio": ev_layer.PRIORITY.get(ev_layer.TYPE_TO_CLASS.get(vtype, ""), 1),
                    "x": x3,
                    "z": z3,
                    "angle": ang,
                    "speed": spd,
                    "edge": road,
                    "routeIndex": int(r.get(tc.VAR_ROUTE_INDEX, 0)),
                    "route": self._ev_routes[vid],
                    "nextTl": nt[0] if nt else None,
                    "nextDist": nt[1] if nt else None,
                    "nextState": nt[2] if nt else None,
                })
            elif road and not road.startswith(":") and vid != "INCIDENT":
                acc = edge_acc.get(road)
                if acc is None:
                    edge_acc[road] = [spd, 1]
                else:
                    acc[0] += spd
                    acc[1] += 1

        # Traffic light states + orchestrator preemption info
        orch = self.ctx.get("orch")
        tls_out = {}
        for tl_id in self._tl_ids:
            try:
                st = traci.trafficlight.getRedYellowGreenState(tl_id)
            except traci.TraCIException:
                continue
            mode = "NORMAL"
            active_reqs = []
            if orch and tl_id in orch.jc:
                jc = orch.jc[tl_id]
                mode = jc.mode
                for req in jc.live():
                    if req.served_since is not None or now >= req.eta - 25.0:
                        active_reqs.append({
                            "veh": req.veh,
                            "kind": req.kind,
                            "prio": req.prio,
                            "eta": round(max(0.0, req.eta - now), 1),
                            "q": round(float(req.q), 1),
                            "served": req.served_since is not None,
                        })
                active_reqs.sort(key=lambda item: (-item["prio"], item["eta"]))
            tls_out[tl_id] = {
                "state": st,
                "mode": mode,
                "reqs": active_reqs[:3],
            }

        edge_load = None
        if self._step_idx % 2 == 0:
            edge_load = {}
            for eid, (s_sum, cnt) in edge_acc.items():
                lim = self._edge_speeds.get(eid, 11.11)
                edge_load[eid] = round(min(1.0, (s_sum / cnt) / max(0.5, lim)), 2)

        mgr = self.ctx.get("tod")
        self._broadcast({
            "type": "frame",
            "t": round(now, 2),
            "step": monitor.STEP,
            "delay_ms": int(self.delay * 1000),
            "clock": mgr.clock_at(now) if mgr else None,
            "day": mgr.day if mgr else None,
            "phase": self.phase,
            "vehs": vehs,
            "evs": evs,
            "tls": tls_out,
            "edgeLoad": edge_load,
        })


def _cli_record():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--algo", default="fixed")
    ap.add_argument("--ev", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--custom")
    ap.add_argument("--tod-mode", default="scenario", choices=["scenario", "off", "on"])
    ap.add_argument("--clock", default="07:30")
    ap.add_argument("--day", default="weekday", choices=tod_signals.DAYS)
    ap.add_argument("--traffic-scale", type=float, default=1.0)
    a = ap.parse_args()
    custom = json.load(open(a.custom, encoding="utf-8")) if a.custom else None
    scn = resolve_scaled_scenario(a.scenario, custom, a.traffic_scale)
    tod = monitor.tod_arg(dict(tod_mode=a.tod_mode, clock=a.clock, day=a.day))
    rec = monitor.Recorder(scn)
    model = run.load_rl(os.path.join(SIM_DIR, "rl_model.pt")) if a.algo == "rl" else None
    res = run.run_episode(scn, a.algo, a.ev, a.seed, model=model, gui=False, on_step=rec, tod=tod)
    rec.finish(res)
    json.dump(rec.to_json(dict(scenario=a.scenario, algo=a.algo, ev=a.ev, seed=a.seed)), open(a.out, "w", encoding="utf-8"))


if __name__ == "__main__":
    _cli_record()
