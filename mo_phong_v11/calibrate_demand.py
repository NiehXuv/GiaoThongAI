#!/usr/bin/env python3
"""
Hieu chuan luu luong cac tuyen (demand.py) theo so do cua 17 vung camera (camera/density_by_period.csv).

Moi (loai ngay, khung gio):
  lap lai N lan:
    1. chay SUMO 900 s (den theo gio cua khung do, xe may + o to, den co dinh, khong xe uu tien), bo 300 s dau
    2. do PCU trung binh trong tung vung camera (ZoneMeter) va so voi PCU do that
    3. moi tuyen di qua it nhat mot vung: nhan luu luong voi exp(ALPHA * trung binh log(that / mo phong)) cua cac vung no di qua
       tuyen khong qua vung nao: nhan voi mot nua he so chung (trung vi), de tong luu luong khong lech qua xa
  giu lan lap co sai lech nho nhat (trung binh |log(mo phong / that)| tren cac vung, + 0.03 moi xe bi teleport)
Ket qua: camera/demand_calib.json (luu luong) - demand.py va scenarios.py tu doc.

Che do --gmaps (v11): them muc tieu MUC TAC Google Maps (gmaps/targets.json, 20 vung) vao cung vong lap:
  - tin hieu cua moi vung Google: g = clip(BETA * (diem Google - diem mo phong), -1, 1)  (Google tac hon -> g > 0 -> tang luong)
  - moi tuyen: nhan exp(ALPHA * trung binh(tin hieu camera cua cac vung no qua + tin hieu Google cua cac vung no qua))
  - NUT THAT CUA RA: duong do o Google gio tan tam phan lon do hang xe don nguoc tu NGOAI mang vao; mang bi cat o bien
    nen tang luong xe chi lam ket xe (teleport) chu khong tao duoc. Moi canh ra bien x co he so toc do F_x (1 = binh thuong):
      d_x = trung binh (theo luu luong cac tuyen qua vung va ra o x) cua (diem Google - diem mo phong)
      F_x <- clip(F_x * exp(-GAMMA * d_x), 0.08, 1)        (Google tac hon -> ha toc do cua ra -> hang xe lan nguoc vao)
  - chon vong lap co: sai lech camera + W_GM * sai lech Google (muc) + 0.03 * teleport nho nhat
  - bat dau tu luu luong camera cua cung khung gio; ket qua ghi vao gmaps/demand_calib_gmaps.json (khong de len ban camera)
  python calibrate_demand.py --gmaps                 (cac khung gio co du lieu Google: weekday noon/afternoon/dusk/night/midnight)

  python calibrate_demand.py                      (14 to hop, 2 tien trinh, ~30 phut)
  python calibrate_demand.py --only weekday:morning --iters 4
Vi sao dung PCU chu khong dung so xe: detector cua nhom du lieu bo sot xe may (so xe la muc toi thieu), PCU it nhay hon.
Gioi han: chi 17 vung (15 canh) co so do; 55 canh con lai chi gian tiep. Mat do vung ngan (14 m, 23 m) dao dong nhieu.
"""
import argparse, json, math, os, sys, time
from multiprocessing import Pool
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")             # nhieu tien trinh song song: 1 luong numpy moi tien trinh, tranh het bo nho OpenBLAS
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)

ALPHA = 0.8
GM_BETA, GM_CLIP, W_GM = 0.7, 1.0, 1.0
EXIT_GAMMA, EXIT_MIN = 0.8, 0.08          # he so toc do canh ra bien (nut that mo phong tac phia ngoai mang)
TELE_PENALTY = 0.03     # moi xe bi teleport (tac nghen > 120 s) cong 0.03 vao sai lech khi chon vong lap tot nhat
CLIP = (0.2, 5.0)
VPH_MIN, VPH_MAX = 1.0, 1200.0
CLOCK = {"early_morning": "05:30", "morning": "08:00", "noon": "12:00", "afternoon": "15:00", "dusk": "18:00",
         "night": "21:00", "midnight": "00:00"}


def fit_error(cmp_):
    return sum(abs(math.log(max(r["sim"], 0.05) / max(r["real"], 0.05))) for r in cmp_["rows"]) / max(len(cmp_["rows"]), 1)


def calibrate(args):
    day, period, iters, end, seed, init, use_gm, use_exits = (list(args) + [False, False])[:8]
    import scenarios as SC, run, demand as DM, camera_data as CD, gmaps_data as GD
    R = DM.routes(SC.net())
    W = dict(init) if init else {r: DM.DEFAULT_VPH for r in R}
    zone_edges = {(z["camera_id"], z["zone"]): set([z["edge"]] + CD.zone_edges(z)) for z in CD.zones()}
    tg = CD.targets(day, period)
    route_zones = {r: [k for k, es in zone_edges.items() if k in tg and es & set(e)] for r, e in R.items()}
    gtg = GD.targets(day, period) if use_gm else {}
    gseg = GD.segments()
    route_segs = {r: [s for s in gtg if set(gseg[s]["edges"]) & set(e)] for r, e in R.items()}
    exits = sorted({e[-1] for e in R.values()})
    F = {x: 1.0 for x in exits} if (gtg and use_exits) else {}
    best, hist = None, []
    for it in range(iters + 1):
        DM._W = {"flows": {day: {period: W}}}                       # luu luong dang thu
        scn = SC.Scenario("calib", "calib", end=end, od_mode="camera", mix="hcmc")
        t0 = time.time()
        res = run.run_episode(scn, "fixed", 0, seed, tod=(CLOCK[period], day), work=f"{SC.TMP}/calib_{day}_{period}{'_gm' if use_gm else ''}",
                              gmaps=bool(gtg), exit_factors=dict(F))
        c = res["camera"]; err = fit_error(c)
        g = res.get("gmaps") if gtg else None; gerr = GD.fit_error(g) if g else 0.0
        hist.append(dict(it=it, err=round(err, 3), total_real=c["total_real"], total_sim=c["total_sim"],
                         within_50pct=c["within_50pct"], teleports=res["teleports"], wall=round(time.time() - t0),
                         gm_err=(round(gerr, 3) if g else None), gm_within_05=(g["within_05"] if g else None),
                         gm_mean_sim=(g["mean_sim"] if g else None), gm_mean_target=(g["mean_target"] if g else None)))
        print(f"[{day} {period}] lap {it}: sai lech {err:.3f}, tong PCU that {c['total_real']} / mo phong {c['total_sim']}, "
              f"{c['within_50pct']}/{c['n']} vung trong +-50%, teleport {res['teleports']}"
              + (f" | Google: sai lech {gerr:.2f} muc, {g['within_05']}/{g['n']} vung <=0.5, diem TB {g['mean_sim']} / that {g['mean_target']}" if g else ""),
              flush=True)
        score = err + W_GM * gerr + TELE_PENALTY * res["teleports"]  # tranh chon vong lap lam mang tac (teleport)
        if best is None or score < best[0]:
            best = (score, dict(W), c, res["teleports"], g, dict(F))
        if F:
            hist[-1]["exits"] = {x: round(f, 3) for x, f in F.items()}
        if it == iters:
            break
        lr = {(r_["camera"], r_["zone"]): 0 for r_ in c["rows"]}
        cam_id = {z["camera"]: z["camera_id"] for z in CD.zones()}
        ratio = {}
        for row in c["rows"]:
            q = row["real"] / max(row["sim"], 0.05)
            ratio[(cam_id[row["camera"]], row["zone"])] = math.log(min(CLIP[1], max(CLIP[0], q)))
        med = sorted(ratio.values())[len(ratio) // 2] if ratio else 0.0
        gsig = {}
        if g:
            for row in g["rows"]:
                if "target" in row:
                    gsig[row["segment"]] = max(-GM_CLIP, min(GM_CLIP, GM_BETA * (row["target"] - row["sim"])))
        if g and F:
            diff = {row["segment"]: row["target"] - row["sim"] for row in g["rows"] if "target" in row}
            for x in F:
                num = den = 0.0
                for r, es in R.items():
                    if es[-1] != x:
                        continue
                    for s in route_segs[r]:
                        if s in diff:
                            num += W[r] * diff[s]; den += W[r]
                if den > 0:
                    F[x] = min(1.0, max(EXIT_MIN, F[x] * math.exp(-EXIT_GAMMA * num / den)))
        for r in W:
            zs = [ratio[k] for k in route_zones[r] if k in ratio] + [gsig[s] for s in route_segs[r] if s in gsig]
            f = math.exp(ALPHA * (sum(zs) / len(zs) if zs else 0.5 * med))
            W[r] = min(VPH_MAX, max(VPH_MIN, W[r] * f))
    _, Wb, cb, tele, gb, Fb = best
    err = fit_error(cb)
    return day, period, {r: round(v, 2) for r, v in Wb.items()}, dict(err=round(err, 3), rows=cb["rows"], total_real=cb["total_real"],
                                                                   total_sim=cb["total_sim"], within_50pct=cb["within_50pct"],
                                                                   n=cb["n"], teleports=tele, history=hist, gmaps=gb,
                                                                   exits={x: round(f, 3) for x, f in Fb.items()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iters", type=int, default=6); ap.add_argument("--end", type=float, default=900)
    ap.add_argument("--procs", type=int, default=2); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", help="vd weekday:morning,weekend:night")
    ap.add_argument("--gmaps", action="store_true", help="them muc tieu muc tac Google Maps, ghi gmaps/demand_calib_gmaps.json")
    ap.add_argument("--exits", action="store_true", help="THU NGHIEM: them nut that o canh ra bien (ket qua 01/12: lam ket xe, khong dung)")
    a = ap.parse_args()
    import demand as DM, camera_data as CD, gmaps_data as GD
    cam = json.load(open(DM.CALIB_JSON, encoding="utf-8")) if os.path.exists(DM.CALIB_JSON) else {}
    OUT = DM.GMAPS_CALIB_JSON if a.gmaps else DM.CALIB_JSON
    out = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    out.setdefault("flows", {}); out.setdefault("fit", {})
    if a.only:
        combos = [tuple(x.split(":")) for x in a.only.split(",")]
    elif a.gmaps:
        combos = [(d, p) for d in CD.DAYS for p in CD.PERIODS if GD.has_targets(d, p)]
    else:
        combos = [(d, p) for d in CD.DAYS for p in CD.PERIODS]
    # khoi dau: luu luong camera da hieu chuan cua cung khung gio (che do --gmaps luon bat dau tu ban camera)
    src = cam if a.gmaps else out
    jobs = [(d, p, a.iters, a.end, a.seed, src.get("flows", {}).get(d, {}).get(p), a.gmaps, a.exits) for d, p in combos]
    print(f"{len(jobs)} khung gio: {', '.join(d + ':' + p for d, p, *_ in jobs)}", flush=True)
    with Pool(a.procs) as pool:
        for day, period, W, fit in pool.imap_unordered(calibrate, jobs):
            out["flows"].setdefault(day, {})[period] = W
            if a.gmaps:
                out.setdefault("exits", {}).setdefault(day, {})[period] = fit.get("exits", {})
            out["fit"].setdefault(day, {})[period] = fit
            out["note"] = ("Luu luong (xe/gio) moi tuyen trong camera/demand_routes.json, hieu chuan bang calibrate_demand.py "
                           "theo PCU trung binh trong 17 vung camera (density_by_period.csv, NTK 17/11)"
                           + (" + muc tac Google Maps 20 vung (gmaps/targets.json)." if a.gmaps else "."))
            if a.gmaps:
                out["gmaps_meta"] = GD.meta()
            json.dump(out, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
            gm = fit.get("gmaps")
            print(f"== xong {day} {period}: sai lech camera {fit['err']}, {fit['within_50pct']}/{fit['n']} vung trong +-50 %"
                  + (f"; Google {gm['err']} muc, {gm['within_05']}/{gm['n']} vung <= 0.5" if gm else ""), flush=True)


if __name__ == "__main__":
    main()
