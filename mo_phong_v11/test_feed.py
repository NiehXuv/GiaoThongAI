#!/usr/bin/env python3
"""Kiem thu congestion_feed:
 (A) parser Google Routes tren phan hoi gia lap dung cau truc tai lieu
 (B) hieu chuan nhu cau tu muc un tac: 'su that' (nhom A x1.8, nhom B x0.4) -> chi con muc NORMAL/SLOW/JAM
     -> khoi phuc he so nhan bat dau tu 1.0 -> do do khop muc va xu huong he so.
"""
import sys, os, csv, json, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import traci, sumolib
import scenarios as SC
import congestion_feed as CF


def encode_polyline(pts):
    out, plat, plng = [], 0, 0
    for lat, lng in pts:
        la, ln = round(lat * 1e5), round(lng * 1e5)
        for d in (la - plat, ln - plng):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63)); v >>= 5
            out.append(chr(v + 63))
        plat, plng = la, ln
    return "".join(out)


def test_parser():
    net = SC.net()
    edges = ["E41", "-E40", "E43"]                       # 3 canh lien tiep J4->J22->J24->J5
    pts = []
    for e in edges:
        shp = net.getEdge(e).getShape()
        for (x, y) in shp:
            lng, lat = net.convertXY2LonLat(x, y)
            pts.append((lat, lng))
    enc = encode_polyline(pts)
    back = CF.decode_polyline(enc)
    assert max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(pts, back)) < 2e-5, "giai ma polyline sai"
    # E41 co n1 diem, -E40 co n2 diem...
    n1 = len(net.getEdge("E41").getShape()); n2 = len(net.getEdge("-E40").getShape()); n3 = len(net.getEdge("E43").getShape())
    resp = {"routes": [{"polyline": {"encodedPolyline": enc},
                        "travelAdvisory": {"speedReadingIntervals": [
                            {"endPolylinePointIndex": n1, "speed": "NORMAL"},
                            {"startPolylinePointIndex": n1, "endPolylinePointIndex": n1 + n2, "speed": "TRAFFIC_JAM"},
                            {"startPolylinePointIndex": n1 + n2, "endPolylinePointIndex": n1 + n2 + n3 - 1, "speed": "SLOW"}]}}]}
    prov = CF.GoogleRoutesProvider("KEY", [], net=net)
    body = prov.request_body({"origin": (10.77, 106.69), "destination": (10.78, 106.70)})
    assert body["extraComputations"] == ["TRAFFIC_ON_POLYLINE"]
    obs = {o.edge: o.level for o in prov.parse(resp, {"edges": edges})}
    print("  parser Google (gia lap):", obs)
    assert obs == {"E41": "NORMAL", "-E40": "TRAFFIC_JAM", "E43": "SLOW"}, obs


FLOWS = SC.BASE


def sim_ratios(mult, seed, end=600, warm=120, edges=None, algo_ctl=None):
    """chay den co dinh, tra ve ti le toc do trung binh {canh}"""
    scn = SC.Scenario("cal", "cal", end=end, scale=1.0, wflow=mult)
    rou = scn.build(seed, os.path.join(SC.TMP, "calfeed"))
    traci.start(["sumo", "-n", SC.NET_PATH, "-r", rou, "--end", str(end), "--step-length", "1", "--seed", str(seed),
                 "--no-warnings", "--no-step-log", "--time-to-teleport", "120"], port=sumolib.miscutils.getFreeSocketPort())
    net = SC.net()
    free = {e.getID(): e.getSpeed() for e in net.getEdges()}
    acc = {}
    while traci.simulation.getTime() < end:
        traci.simulationStep()
        if traci.simulation.getTime() > warm:
            CF.sim_levels(traci, edges, free, acc)
    traci.close()
    return CF.summarize_levels(acc, edges)


def test_calibration(tA=1.8, tB=0.4, tag=""):
    truth = {i: (tA if i in SC.GROUP_A else tB) for i in range(len(FLOWS))}
    flows_edges = {i: e for i, (_, e) in enumerate(FLOWS)}
    all_edges = sorted({e for es in flows_edges.values() for e in es if not SC.net().getEdge(e).getLength() < 5})
    r_true = sim_ratios(truth, seed=11, edges=all_edges)
    # chi giu lai canh co xe thuong xuyen: bo canh khong co du lieu (ti le =1.0 do khong co xe)
    obs = {e: CF.ratio_to_level(r) for e, r in r_true.items()}
    # ghi/doc qua CSV de kiem thu provider
    p = os.path.join(SC.TMP, "calfeed", "observed.csv")
    os.makedirs(os.path.join(SC.TMP, "calfeed"), exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["edge", "level"])
        for e, l in obs.items(): w.writerow([e, l])
    observed = {o.edge: o.level for o in CF.CsvProvider(p).fetch()}
    assert observed == obs
    dist = {l: sum(v == l for v in obs.values()) for l in CF.LEVELS}
    print("  phan bo muc quan sat:", dist)
    runner = lambda m: sim_ratios(m, seed=22, edges=all_edges)       # seed khac -> co nhieu quan sat
    r0 = runner({i: 1.0 for i in truth})
    agree0 = sum(CF.ratio_to_level(r0[e]) == observed[e] for e in observed) / len(observed)
    print(f"  truoc hieu chuan (tat ca x1.0): khop muc = {agree0:.0%}")
    mult, agree, hist = CF.calibrate(observed, None, flows_edges, runner, iters=6)
    a = [mult[i] for i in truth if i in SC.GROUP_A]; b = [mult[i] for i in truth if i not in SC.GROUP_A]
    print(f"  sau hieu chuan: khop muc = {agree:.0%}; he so nhom A trung binh = {sum(a)/len(a):.2f} (that {tA}), nhom B = {sum(b)/len(b):.2f} (that {tB})")
    json.dump({"truth_A": tA, "truth_B": tB, "agree_before": agree0, "agree_after": agree,
               "A_mean": sum(a) / len(a), "B_mean": sum(b) / len(b), "levels": dist,
               "mult": {str(k): v for k, v in mult.items()}, "history": [(h[1]) for h in hist]},
              open(f"calib_result{tag}.json", "w", encoding="utf-8"), indent=1)
    return agree0, agree


if __name__ == "__main__":
    print("(A) parser Google Routes"); test_parser(); print("  OK")
    print("(B1) hieu chuan: nhu cau that THAP (A x1.8, B x0.4)"); test_calibration(1.8, 0.4, "_thap")
    print("(B2) hieu chuan: nhu cau that CAO (A x2.4, B x0.6)"); test_calibration(2.4, 0.6, "_cao")
