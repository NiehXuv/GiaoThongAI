#!/usr/bin/env python3
"""
Uoc luong NGUONG doi ti so toc do -> mau (xanh/vang/do) tu chinh du lieu Google Maps.

Vi sao: Google khong cong bo nguong; nguong tu dat 0.75 / 0.40 cho mo phong thoang hon Google mot bac o moi khung gio,
du thu tu cac duong tac (duong nao tac hon) da khop vua (Spearman ~0.6 luc 18:00). Mang SUMO 2 lan/chieu, rong hon va
thoang hon duong that, nen ti so toc do mo phong cao hon; nguong uoc luong hap thu phan lech nay (mo hinh quan sat).
Cach lam: chay luong xe CAMERA (khong dung Google de chinh luong) cho moi khung gio co du lieu Google, 2 seed, den co dinh
theo gio; giu cac o 25 m x cua so 60 s (ti so toc do); thu luoi nguong (xanh 0.50-0.95, do 0.10-0.60) va chon cap
cho sai lech trung binh |diem mo phong - diem Google| nho nhat tren tat ca khung gio x vung.
2 tham so / ~100 quan sat. Ket qua: gmaps/thu_nghiem_nguong_mau.json.
KET QUA 01/12/2026 (THU NGHIEM, KHONG AP DUNG): nguong tot nhat nam o bien luoi (xanh 0.95, do 0.10), sai lech 0.46 -> 0.38
nhung kiem tra cheo bo-mot-khung-gio cho thay toi, khuya, tan tam TE HON (TB 0.41) -> giu nguong mac dinh 0.75 / 0.40.
Muon ap dung nguong uoc luong: doi ten file thanh gmaps/nguong_mau.json (gmaps_data.py tu doc).
  python fit_thresholds.py            (~10 phut, 2 tien trinh)
"""
import json, os, sys, time
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
CLOCK = {"early_morning": "05:30", "morning": "08:00", "noon": "12:00", "afternoon": "15:00", "dusk": "18:00",
         "night": "21:00", "midnight": "00:00"}


def job(a):
    day, per, seed = a
    import scenarios as SC, run
    scn = SC.Scenario("fit", "fit", end=900, od_mode="camera", mix="hcmc")
    r = run.run_episode(scn, "fixed", 0, seed, tod=(CLOCK[per], day), work=f"{SC.TMP}/fit_{per}_{seed}", camera=False, gmaps="bins")
    return day, per, seed, r["gmaps"]["bins"], r["teleports"]


def main():
    import gmaps_data as GD, camera_data as CD
    from scipy.stats import spearmanr
    combos = [(d, p) for d in CD.DAYS for p in CD.PERIODS if GD.has_targets(d, p)]
    jobs = [(d, p, s) for d, p in combos for s in (1, 2)]
    t0 = time.time()
    with Pool(2) as pool:
        res = pool.map(job, jobs)
    print(f"{len(res)} lan chay, {time.time() - t0:.0f} s")
    obs = []                                          # (khung gio, vung, google, bins cua moi seed)
    for d, p in combos:
        tg = GD.targets(d, p)
        for s in tg:
            bl = [b[s] for (dd, pp, sd, b, _) in res if (dd, pp) == (d, p) and s in b]
            if bl:
                obs.append((d, p, s, tg[s]["score"], bl))

    def err(tg_, tj_, by=None):
        e = []
        for d, p, s, g, bl in obs:
            sims = [GD.scores_from_bins({s: b}, tg_, tj_)[s] for b in bl]
            e.append((p, abs(sum(sims) / len(sims) - g)))
        if by:
            return {k: round(sum(x for q, x in e if q == k) / max(1, sum(1 for q, _ in e if q == k)), 3) for k in by}
        return sum(x for _, x in e) / len(e)
    grid = [(round(a / 100, 2), round(b / 100, 2)) for a in range(50, 96, 5) for b in range(10, 61, 5) if b + 10 <= a]
    scored = sorted((err(a, b), a, b) for a, b in grid)
    best = scored[0]
    pers = [p for _, p in combos]
    # kiem tra cheo bo-mot-khung-gio: uoc luong nguong tren 4 khung gio, do sai lech o khung gio con lai
    cv = {}
    full = obs[:]
    for hold in pers:
        obs[:] = [o for o in full if o[1] != hold]
        _, a_, b_ = min((err(a, b), a, b) for a, b in grid)
        obs[:] = [o for o in full if o[1] == hold]
        cv[hold] = dict(t_green=a_, t_jam=b_, err_heldout=round(err(a_, b_), 3), err_default=round(err(0.75, 0.40), 3))
    obs[:] = full
    # thu tu: ti so toc do TB mo phong vs diem Google
    import statistics as st
    ratios = [st.mean(st.mean(sum(w * r for w, r in wb) / sum(w for w, _ in wb) for wb in b if sum(w for w, _ in wb) > 0) for b in bl) for _, _, _, _, bl in obs]
    rho = spearmanr([o[3] for o in obs], [-x for x in ratios])
    out = dict(t_green=best[1], t_jam=best[2], err_fitted=round(best[0], 3), err_default=round(err(0.75, 0.40), 3),
               by_period_fitted=err(best[1], best[2], pers), by_period_default=err(0.75, 0.40, pers),
               n_obs=len(obs), seeds=[1, 2], cross_validation=cv,
               cv_err_mean=round(sum(v["err_heldout"] for v in cv.values()) / len(cv), 3), spearman_google_vs_sim_slowness=round(float(rho.statistic), 3),
               spearman_p=float(rho.pvalue), top5=[dict(err=round(e, 3), t_green=a, t_jam=b) for e, a, b in scored[:5]],
               note="nguong uoc luong tu luong xe camera (khong dung Google de chinh luong); dung de doi ti so toc do mo phong ra mau Google")
    json.dump(out, open(os.path.join(HERE, "gmaps", "thu_nghiem_nguong_mau.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "top5"}, ensure_ascii=False, indent=1))
    print("top5:", out["top5"])


if __name__ == "__main__":
    main()
