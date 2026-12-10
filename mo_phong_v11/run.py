#!/usr/bin/env python3
"""Chay 1 kich ban voi 1 thuat toan (+/- lop uu tien xe) va do ket qua.

  python run.py --scenario s04_bon_loai_J26 --algo mp --ev 1 --seed 1
  algo: fixed | act | mp | rl      ev: 0 = tat; 1 = lop uu tien v6 (hang doi gia dinh); 2 = lop uu tien v7 (do hang doi moi canh)
                                   3 = lop uu tien v10 (chi do hang doi o canh co camera that, con lai gia dinh)
  python run.py --scenario s01_hai_den --algo fixed --ev 2 --clock 07:30 --day weekday     (den theo gio thuc te, xem tod_signals.py)
"""
import argparse, json, os, sys, time, tempfile
import xml.etree.ElementTree as ET
if "SUMO_HOME" in os.environ:
    sys.path.append(os.path.join(os.environ["SUMO_HOME"], "tools"))
import traci, sumolib
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import scenarios as SC
import base_ctl, ev_layer, tod_signals, camera_data, demand, gmaps_data
from base_ctl import FixedCtl, MaxPressureCtl

STEP = 0.5
EV_TYPES = set(ev_layer.TYPE_TO_CLASS)


class QuietOrch(ev_layer.Orchestrator):
    def log(self, now, msg):
        self.events.append(f"[t={now:6.1f}] {msg}")


def load_rl(path):
    import torch
    from rl_ctl import QNet, RLCtl
    m = QNet(); m.load_state_dict(torch.load(path, map_location="cpu")); m.eval()
    return m


def make_base(algo, model=None):
    if algo == "fixed":
        return FixedCtl()
    if algo == "mp":
        return MaxPressureCtl()
    if algo == "cyc":
        from base_ctl import ShortCycleCtl
        return ShortCycleCtl()
    if algo == "act":
        from base_ctl import ActuatedCtl
        return ActuatedCtl()
    if algo == "rl":
        from rl_ctl import RLCtl
        return RLCtl(model=model)
    raise ValueError(algo)


def make_tod(scn, tod="scenario"):
    """tod: "scenario" = theo kich ban (scn.clock/scn.day) | None/False/"off" = tat (den netconvert nhu v8)
            | ("HH:MM", "weekday"|"weekend") = ep gio nay cho moi kich ban.  -> TodManager hoac None"""
    if tod == "scenario":
        if getattr(scn, "clock", None):
            tod = (scn.clock, scn.day)
        elif getattr(scn, "od_mode", "") in ("camera", "gmaps"):
            tod = ("07:30", scn.day or "weekday")      # luong xe camera luon di cung den theo gio (mac dinh cao diem sang)
        else:
            tod = None
    if not tod or tod == "off":
        return None
    return tod_signals.TodManager(tod[0], tod[1] if len(tod) > 1 and tod[1] else "weekday")


def run_episode(scn, algo, ev, seed, model=None, work=None, gui=False, ctl=None, verbose=False, quiet_ev_log=True, on_step=None, ctx=None, gui_args=None,
                tod="scenario", camera=True, gmaps=True, exit_factors=None):
    """ev: 0 tat | 1 v6 (hang doi gia dinh) | 2 v7 (do hang doi moi canh) | 3 v10 (chi do hang doi o canh co camera that)
    camera=True: dat detector o 17 vung camera, cuoi lan chay so PCU mo phong voi so do that (res['camera'])
    gmaps=True : do muc tac + mat do tren 20 vung Google Maps (res['gmaps'])
    exit_factors: {canh ra bien: he so toc do}; None = theo luong xe "gmaps" cua khung gio (demand.exit_factors), luong khac: khong"""
    work = work or tempfile.mkdtemp(prefix="lab_")
    mgr = make_tod(scn, tod)
    # gio + loai ngay cua lan chay: quyet dinh ca den (neu bat) lan khung gio cua nhu cau camera va so do de so sanh
    clock, day = (mgr.clock, mgr.day) if mgr else (scn.clock or "07:30", scn.day or "weekday")
    dday, dper = scn.demand_period(clock, day)
    rou = scn.build(seed, work, clock=clock, day=day)
    trip = os.path.join(work, f"trip_{scn.name}_{algo}_{ev}_{seed}.xml")
    cmd = ["sumo-gui" if gui else "sumo", "-n", SC.NET_PATH, "-r", rou, "--begin", "0", "--end", str(scn.end),
           "--step-length", str(STEP), "--seed", str(seed), "--no-warnings", "--no-step-log",
           "--tripinfo-output", trip, "--time-to-teleport", "120", "--ignore-junction-blocker", "10", "--duration-log.disable", "true"]
    if scn.vmix == "hcmc":
        cmd += ["--lateral-resolution", demand.LATERAL_RES]       # mo hinh lan phu: xe may di song song, len giua o to
    meter = None
    if camera:
        det = os.path.join(work, "camera_detectors.add.xml")
        owner = camera_data.write_detectors(SC.net(), det)
        cmd += ["-a", det]
        meter = camera_data.ZoneMeter(owner, warmup=min(300.0, scn.end / 3))
    gmeter = gmaps_data.GMapsMeter(warmup=min(300.0, scn.end / 3)) if gmaps and os.path.exists(gmaps_data.SEG_JSON) else None
    if gui:
        cmd += (gui_args if gui_args is not None else ["--start"])
    traci.start(cmd, port=sumolib.miscutils.getFreeSocketPort())
    if exit_factors is None:
        exit_factors = demand.exit_factors(dday, dper) if getattr(scn, "od_mode", "") == "gmaps" else {}
    for e, f in exit_factors.items():          # nut that o cua ra: tac phia ngoai mang don nguoc vao
        for i in range(traci.edge.getLaneNumber(e)):
            l = f"{e}_{i}"
            traci.lane.setMaxSpeed(l, max(0.3, SC.net().getEdge(e).getLanes()[i].getSpeed() * f))
    if mgr:
        mgr.start()                      # dat chuong trinh den theo gio TRUOC khi tao bo dieu khien (chung doc chuong trinh "0")
    base = ctl() if callable(ctl) else (ctl or make_base(algo, model))
    ev_net = ev_layer.Net(SC.NET_PATH)
    if mgr:
        mgr.patch_net(ev_net)
    orch = QuietOrch(ev_net, [], 4, queue_mode={1: "assumed", 2: "sim", 3: "camera"}.get(ev, "sim")) if ev else None
    if ctx is not None:
        ctx["orch"], ctx["base"], ctx["tod"], ctx["meter"] = orch, base, mgr, meter
        ctx["gmeter"] = gmeter
        ctx["demand"] = (dday, dper)
    net_info = ev_layer.Net(SC.NET_PATH)
    last_state, violations, switches = {}, 0, 0
    ev_stop = {}; ev_seen = {}
    halting_sum = 0.0; steps = 0; teleports = 0; departed = 0
    t0 = time.time()
    while traci.simulation.getTime() < scn.end - 1e-6:
        traci.simulationStep()
        now = traci.simulation.getTime()
        busy = {tl for tl, j in orch.jc.items() if j.mode != "NORMAL"} if orch else set()
        base.step(now, busy)
        if orch:
            orch.step(now)
        if mgr:
            mgr.step(now, orch, base)
        if meter:
            meter(traci, now)
        if gmeter:
            gmeter(traci, now)
        if on_step:
            on_step(base, now)
        # kiem tra an toan: khong co 2 huong xung dot cung xanh 'G' (chi kiem khi trang thai doi)
        for tl in traci.trafficlight.getIDList():
            st = traci.trafficlight.getRedYellowGreenState(tl)
            if last_state.get(tl) != st:
                last_state[tl] = st
                if tl in net_info.foes:
                    G = [i for i, c in enumerate(st) if c == "G"]
                    for a in G:
                        for b in G:
                            if a < b and tl in net_info.links and (net_info.foe(tl, a, b) or net_info.foe(tl, b, a)):
                                violations += 1
        ids = traci.vehicle.getIDList()
        for v in ids:
            if traci.vehicle.getTypeID(v) in EV_TYPES:
                ev_seen[v] = now
                if traci.vehicle.getSpeed(v) < 0.1:
                    ev_stop[v] = ev_stop.get(v, 0.0) + STEP
        halting_sum += sum(1 for v in ids if traci.vehicle.getSpeed(v) < 0.1)
        steps += 1
        teleports += traci.simulation.getStartingTeleportNumber()
        departed += traci.simulation.getDepartedNumber()
    # xe con ke lai trong mang: lay timeLoss tich luy
    inside_loss = 0.0; inside_n = 0; inside_ev = {}; tl_all = []; wait_all = []
    for v in traci.vehicle.getIDList():
        tl_ = traci.vehicle.getTimeLoss(v)
        if traci.vehicle.getTypeID(v) in EV_TYPES:
            inside_ev[v] = (traci.vehicle.getTypeID(v), traci.vehicle.getDeparture(v) if hasattr(traci.vehicle, "getDeparture") else 0, tl_)
        else:
            inside_loss += tl_; inside_n += 1; tl_all.append(tl_)
            wait_all.append(traci.vehicle.getAccumulatedWaitingTime(v))
    traci.close()
    root = ET.parse(trip).getroot()
    arr_loss, arr_n, arr_wait, arr_dur = 0.0, 0, 0.0, 0.0
    evres = {}
    for t in root.findall("tripinfo"):
        if t.get("vType") in EV_TYPES:
            evres[t.get("id")] = dict(kind=ev_layer.TYPE_TO_CLASS[t.get("vType")], depart=float(t.get("depart")),
                                      duration=float(t.get("duration")), wait=float(t.get("waitingTime")),
                                      timeLoss=float(t.get("timeLoss")), stopped=ev_stop.get(t.get("id"), 0.0),
                                      finished=True)
        elif t.get("id") != "INCIDENT":
            arr_loss += float(t.get("timeLoss")); arr_wait += float(t.get("waitingTime")); arr_dur += float(t.get("duration")); arr_n += 1
            tl_all.append(float(t.get("timeLoss"))); wait_all.append(float(t.get("waitingTime")))
    for v, (ty, _, tl_) in inside_ev.items():
        evres[v] = dict(kind=ev_layer.TYPE_TO_CLASS[ty], depart=None, duration=None, wait=None, timeLoss=tl_,
                        stopped=ev_stop.get(v, 0.0), finished=False)
    n_dep = max(arr_n + inside_n, 1)
    res = dict(scenario=scn.name, algo=algo, ev=int(bool(ev)), seed=seed,
               veh_departed=arr_n + inside_n, veh_arrived=arr_n, veh_inside=inside_n,
               mean_timeloss=round((arr_loss + inside_loss) / n_dep, 2),
               mean_wait_arrived=round(arr_wait / max(arr_n, 1), 2),
               mean_halting=round(halting_sum / max(steps, 1), 2),
               teleports=teleports, safety_violations=violations, switches=getattr(base, "n_switch", 0),
               ev_results=evres, wall_s=round(time.time() - t0, 1),
               tod=(dict(clock=mgr.clock, day=mgr.day, plan_changes=mgr.n_switch, log=mgr.events) if mgr else None),
               demand=dict(mode=scn.od_mode, mix=scn.vmix, day=dday, period=dper, scale=scn.scale,
                           calibrated=(demand.is_calibrated(dday, dper) if scn.od_mode == "camera" else
                                       (demand.has_gmaps(dday, dper) if scn.od_mode == "gmaps" else None))),
               camera=(meter.compare(dday, dper) if meter else None),
               gmaps=(gmeter.compare(dday, dper, keep_bins=(gmaps == "bins")) if gmeter else None),
               exit_factors={e: round(f, 3) for e, f in exit_factors.items()} or None,
               ev_log=(orch.events if orch else []))
    # phan bo theo tung xe (do cong bang): moi xe thuong da xuat phat, ca xe con trong mang
    def _pct(xs, q):
        if not xs: return 0.0
        xs = sorted(xs); i = min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))
        return round(xs[i], 2)
    res.update(tl_p50=_pct(tl_all, 0.5), tl_p95=_pct(tl_all, 0.95), tl_max=round(max(tl_all, default=0.0), 1),
               wait_p95=_pct(wait_all, 0.95), wait_max=round(max(wait_all, default=0.0), 1),
               sim_s=round(steps * STEP, 1), n_tls=len(last_state))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True); ap.add_argument("--algo", default="fixed")
    ap.add_argument("--ev", type=int, default=1); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--model", default=os.path.join(HERE, "rl_model.pt")); ap.add_argument("--gui", action="store_true")
    ap.add_argument("--delay", type=int, default=100, help="ms giua 2 buoc khi mo SUMO (--gui); 0 = nhanh nhat, 100-200 = gan toc do that")
    ap.add_argument("--json"); ap.add_argument("--log", action="store_true")
    ap.add_argument("--clock", help="HH:MM: gio dong ho luc t=0; den chay theo lich thuc te suy tu signal_timing.csv (ghi de gio cua kich ban)")
    ap.add_argument("--day", default="weekday", choices=tod_signals.DAYS, help="loai ngay khi dung --clock")
    ap.add_argument("--no-tod", action="store_true", help="tat den theo gio ke ca khi kich ban co gio (dung den netconvert nhu v8)")
    a = ap.parse_args()
    lib = SC.library()
    model = load_rl(a.model) if a.algo == "rl" else None
    tod = "off" if a.no_tod else ((a.clock, a.day) if a.clock else "scenario")
    r = run_episode(lib[a.scenario], a.algo, a.ev, a.seed, model=model, gui=a.gui, tod=tod,
                    gui_args=["--start", "--delay", str(max(0, a.delay))] if a.gui else None)
    if a.log:
        print("\n".join((r["tod"]["log"] if r["tod"] else []) + r["ev_log"]))
    if r.get("camera"):
        print(camera_data.fmt_compare(r["camera"]))
    if r.get("gmaps"):
        print(gmaps_data.fmt_compare(r["gmaps"]))
    r2 = {k: v for k, v in r.items() if k not in ("ev_log", "camera", "gmaps")}
    print(json.dumps(r2, indent=1, ensure_ascii=False))
    if a.json:
        json.dump(r, open(a.json, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
