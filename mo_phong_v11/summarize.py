#!/usr/bin/env python3
"""Tong hop results.jsonl -> summary.json + bang markdown."""
import json, sys, collections, statistics as st

def load(path):
    return [json.loads(l) for l in open(path, encoding="utf-8")]

def agg(rows):
    g = collections.defaultdict(list)
    for r in rows: g[(r["scenario"], r["config"])].append(r)
    out = {}
    for (sc, cfg), rs in g.items():
        evt, evs, nf = [], [], 0
        bykind = collections.defaultdict(lambda: {"t": [], "s": [], "nf": 0})
        for r in rs:
            for k, v in r["ev_results"].items():
                kd = v["kind"]
                evs.append(v["stopped"]); bykind[kd]["s"].append(v["stopped"])
                if v["finished"]:
                    evt.append(v["duration"]); bykind[kd]["t"].append(v["duration"])
                else:
                    nf += 1; bykind[kd]["nf"] += 1
        m = lambda x: (sum(x) / len(x)) if x else None
        out[(sc, cfg)] = dict(
            n=len(rs), other_loss=m([r["mean_timeloss"] for r in rs]), halting=m([r["mean_halting"] for r in rs]),
            arrived=m([r["veh_arrived"] for r in rs]), departed=m([r["veh_departed"] for r in rs]),
            teleports=sum(r["teleports"] for r in rs), violations=sum(r["safety_violations"] for r in rs),
            ev_time=m(evt), ev_stopped=m(evs), ev_unfinished=nf, ev_n=len(evs),
            kinds={k: dict(time=m(v["t"]), stopped=m(v["s"]), unfinished=v["nf"]) for k, v in bykind.items()})
    return out

if __name__ == "__main__":
    rows = load(sys.argv[1] if len(sys.argv) > 1 else "results.jsonl")
    A = agg(rows)
    cfgs = ["fixed", "cyc12", "act", "mp", "rl", "fixed+EVv6", "fixed+EVv7", "act+EVv7", "mp+EVv7", "rl+EVv7",
            "fixed+EVv10", "mp+EVv10", "rl+EVv10"]
    scs = sorted({s for s, _ in A})
    f = lambda x, d=1: "-" if x is None else f"{x:.{d}f}"
    print("| kich ban | cau hinh | xe thuong: time loss (s) | EV: thoi gian (s) | EV: dung (s) | EV khong toi | teleport | vi pham an toan |")
    print("|---|---|---|---|---|---|---|---|")
    for s in scs:
        for c in cfgs:
            if (s, c) in A:
                a = A[(s, c)]
                print(f"| {s} | {c} | {f(a['other_loss'])} | {f(a['ev_time'])} | {f(a['ev_stopped'])} | {a['ev_unfinished']}/{a['ev_n']} | {a['teleports']} | {a['violations']} |")
    json.dump({f"{s}|{c}": a for (s, c), a in A.items()}, open("summary.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
