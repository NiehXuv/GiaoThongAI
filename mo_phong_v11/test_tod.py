#!/usr/bin/env python3
"""Kiem thu den theo gio (tod_signals.py): do chu ky THUC TE trong SUMO va doi chieu voi lich suy tu CSV.

  python test_tod.py            (mat ~1 phut)
Kiem tra: (1) lich phu du 24 h, tong pha = chu ky; (2) chu ky do duoc trong mo phong = chu ky theo lich, truoc va sau
moc doi ke hoach; (3) doi ke hoach dung vao dau chu ky; (4) khong co hai huong xung dot cung xanh; (5) tat den theo gio
thi chuong trinh giong mang goc.
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
if "SUMO_HOME" in os.environ:
    sys.path.append(os.path.join(os.environ["SUMO_HOME"], "tools"))
import traci
import scenarios as SC, run, tod_signals as TS

FAIL = []


def check(ok, msg):
    print(("  ok   " if ok else "  LOI  ") + msg)
    if not ok:
        FAIL.append(msg)


def test_tables():
    pl = TS.plans()
    print("1) Lich 24 h")
    for day in TS.DAYS:
        bad = []
        for tl in pl.tl:
            for m in range(0, TS.DAYMIN, 5):
                a = pl.at(tl, m, day); pr = pl.program(tl, m, day)
                if abs(sum(d for d, _ in pr) - a["cycle"]) > 1e-6 and (a["green"] is not None or len(pr) > 1):
                    bad.append((tl, m))
                if any(d < 3 for d, _ in pr):
                    bad.append((tl, m, "pha < 3 s"))
                if [s for _, s in pr][:len(pl.net_prog[tl])] != [s for _, s in pl.net_prog[tl]] and len(pl.net_prog[tl]) > 1:
                    bad.append((tl, m, "doi thu tu pha"))
        check(not bad, f"{day}: moi nut, moi 5 phut: tong pha = chu ky, pha >= 3 s, giu thu tu pha cua mang {bad[:3]}")


class Watch:
    """ghi thoi diem bat dau pha 0 cua tung nut -> chu ky do duoc"""

    def __init__(self):
        self.last, self.starts, self.viol = {}, {}, 0

    def __call__(self, base, now):
        for tl in traci.trafficlight.getIDList():
            if traci.trafficlight.getProgram(tl) != "0":
                continue
            ph = traci.trafficlight.getPhase(tl)
            if self.last.get(tl) != ph:
                if ph == 0:
                    self.starts.setdefault(tl, []).append(now)
                self.last[tl] = ph

    def cycles(self, tl, t0=0, t1=1e9):
        s = [x for x in self.starts.get(tl, []) if t0 <= x <= t1]
        return [round(b - a, 1) for a, b in zip(s, s[1:])]


def test_sim():
    pl = TS.plans()
    print("2) Chu ky do trong SUMO, 07:30 ngay thuong, den co dinh, khong xe uu tien")
    scn = SC.Scenario("t_tod", "test", end=400, scale=0.6)
    w = Watch()
    r = run.run_episode(scn, "fixed", 0, 1, on_step=w, tod=("07:30", "weekday"), camera=False, gmaps=False)
    for tl in sorted(pl.tl):
        want = pl.at(tl, 450, "weekday")["cycle"] if len(pl.net_prog[tl]) > 1 or pl.at(tl, 450, "weekday")["green"] is not None else None
        got = set(w.cycles(tl))
        if want is None:
            continue
        check(got == {float(want)}, f"{tl}: do duoc {sorted(got)} s, lich {want} s")
    check(r["safety_violations"] == 0, "khong co hai huong xung dot cung xanh")

    print("3) Doi ke hoach giua kich ban: 05:52 -> 06:07 (06:00: cum J1 60 -> 84 s, K0/J8 48 -> 81 s), den co dinh")
    scn = SC.Scenario("t_tod2", "test", end=900, scale=0.5)
    w = Watch(); ctx = {}
    r = run.run_episode(scn, "fixed", 0, 1, on_step=w, ctx=ctx, tod=("05:52", "weekday"), camera=False, gmaps=False)
    mgr = ctx["tod"]
    for tl, c0, c1 in (("J1", 60, 84), ("C1", 60, 84), ("J26", 60, 84), ("J6", 60, 84), ("J27", 60, 84), ("K0", 48, 81), ("J8", 48, 81)):
        before, after = set(w.cycles(tl, 0, 470)), set(w.cycles(tl, 560, 900))
        check(before == {float(c0)} and after == {float(c1)}, f"{tl}: truoc 06:00 {sorted(before)} s, sau {sorted(after)} s (lich {c0} -> {c1})")
    n = sum(1 for tl in pl.tl if pl.at(tl, 5 * 60 + 55, "weekday")["key"] != pl.at(tl, 6 * 60 + 5, "weekday")["key"])
    check(r["tod"]["plan_changes"] == n, f"so nut doi ke hoach = {r['tod']['plan_changes']} (lich: {n})")
    late = [e for e in mgr.events[1:] if float(e.split("]")[0].split("=")[1]) > 480 + 61]
    check(not late, f"moi nut doi trong vong 1 chu ky cu (<= 60 s) sau 06:00 {late[:1]}")
    check(r["safety_violations"] == 0, "khong co hai huong xung dot cung xanh")

    print("4) Thuat toan nen + lop uu tien xe chay cung den theo gio (s16: luong camera + xe may, doi ke hoach luc xe cuu hoa dang trong mang)")
    for algo in ("fixed", "mp", "act"):
        r = run.run_episode(SC.library()["s16_sang_som_doi_ke_hoach"], algo, 2, 1)
        e = list(r["ev_results"].values())[0]
        check(r["safety_violations"] == 0 and r["teleports"] == 0 and e["finished"],
              f"{algo}+EV: an toan, khong teleport, xe uu tien toi dich (dung {e['stopped']} s, {r['tod']['plan_changes']} nut doi ke hoach)")

    print("5) Tat den theo gio -> chuong trinh cua mang goc")
    w = Watch()
    run.run_episode(SC.Scenario("t_off", "test", end=200, scale=0.3), "fixed", 0, 1, on_step=w, tod="off", camera=False, gmaps=False)
    check(set(w.cycles("C1")) == {90.0}, f"C1 chu ky {sorted(set(w.cycles('C1')))} s (mang goc 90 s)")


if __name__ == "__main__":
    test_tables(); test_sim()
    print("\nKET QUA:", "DAT" if not FAIL else f"{len(FAIL)} LOI")
    sys.exit(1 if FAIL else 0)
