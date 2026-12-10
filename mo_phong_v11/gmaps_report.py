#!/usr/bin/env python3
"""
Bao cao sau khi hieu chuan camera + Google Maps (calibrate_demand.py --gmaps):
  gmaps/mat_do_theo_khung_gio.csv : moi khung gio x vung Google: diem Google, diem mo phong, ti so toc do, xe/km, PCU/km
  gmaps/do_khop_truoc_sau.csv     : moi khung gio: sai lech Google va camera TRUOC (luu luong camera) va SAU (camera + Google)
  gmaps/hinh_do_khop.png, gmaps/hinh_mat_do.png
  python gmaps_report.py
"""
import csv, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import demand as DM, camera_data as CD

ORDER = ["early_morning", "morning", "noon", "afternoon", "dusk", "night", "midnight"]


def main():
    d = json.load(open(DM.GMAPS_CALIB_JSON, encoding="utf-8"))
    out_dir = os.path.join(HERE, "gmaps")
    rows, fit = [], []
    for day, pers in d["fit"].items():
        for per in sorted(pers, key=ORDER.index):
            f = pers[per]; h = f["history"]; g = f.get("gmaps") or {}
            h0 = h[0]; best = min(h, key=lambda x: x["err"] + (x["gm_err"] or 0) + 0.03 * x["teleports"])
            fit.append(dict(day=day, period=per, period_vi=CD.PERIOD_VI[per],
                            google_mean=h0["gm_mean_target"], sim_mean_before=h0["gm_mean_sim"], sim_mean_after=best["gm_mean_sim"],
                            gm_err_before=h0["gm_err"], gm_err_after=best["gm_err"],
                            gm_within05_before=h0["gm_within_05"], gm_within05_after=best["gm_within_05"], n_segments=g.get("n"),
                            cam_err_before=h0["err"], cam_err_after=best["err"],
                            cam_within50_before=h0["within_50pct"], cam_within50_after=best["within_50pct"],
                            teleports_before=h0["teleports"], teleports_after=best["teleports"], best_iter=best["it"]))
            for r in g.get("rows", []):
                rows.append(dict(day=day, period=per, segment=r["segment"], street=r["street"], direction=r["direction"],
                                 length_m=r["length_m"], google=r.get("target"), sim=r["sim"], speed_ratio=r["speed_ratio"],
                                 veh_per_km=r["veh_per_km"], pcu_per_km=r["pcu_per_km"], n_frames=r.get("n_frames")))
    for name, data in (("mat_do_theo_khung_gio.csv", rows), ("do_khop_truoc_sau.csv", fit)):
        with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0])); w.writeheader(); w.writerows(data)
    for x in fit:
        print(f"{x['day']} {x['period']:10s} Google TB {x['google_mean']}: mo phong {x['sim_mean_before']} -> {x['sim_mean_after']} | "
              f"sai lech Google {x['gm_err_before']} -> {x['gm_err_after']} muc ({x['gm_within05_before']} -> {x['gm_within05_after']}/{x['n_segments']} vung <=0.5) | "
              f"camera {x['cam_err_before']} -> {x['cam_err_after']} | teleport {x['teleports_before']} -> {x['teleports_after']}")
    charts(fit, rows, out_dir)


def charts(fit, rows, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    TXT, TXT2, GRID = "#191919", "#666666", "#e6e6e6"
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": TXT2,
                         "xtick.color": TXT2, "ytick.color": TXT2, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False})
    # hinh 1: diem tac TB Google va mo phong theo khung gio (1 truc: diem 1-4) + sai lech
    lab = [x["period_vi"] for x in fit]; xs = np.arange(len(fit)); w = 0.36
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    g = [x["google_mean"] for x in fit]; m = [x["sim_mean_after"] for x in fit]
    ax.bar(xs - w / 2 - 0.01, g, w, color="#f47230", label="Google Maps (trung bình 20 vùng)", edgecolor="white")
    ax.bar(xs + w / 2 + 0.01, m, w, color="#257de0", label="Mô phỏng (lưu lượng hiệu chuẩn)", edgecolor="white")
    lab = [f"{x['period_vi']}\nlệch {x['gm_err_after']:.2f} mức\n{x['gm_within05_after']}/{x['n_segments']} vùng ≤ 0,5".replace(".", ",") for x in fit]
    ax.axhline(1, color=TXT2, lw=0.6); ax.set_ylim(0.8, 3.0); ax.set_yticks([1, 1.5, 2, 2.5, 3])
    ax.set_yticklabels(["1 xanh", "1,5", "2 vàng", "2,5", "3"])
    ax.set_xticks(xs); ax.set_xticklabels(lab, fontsize=8); ax.grid(axis="x", visible=False)
    ax.set_ylabel("Mức tắc trung bình"); ax.legend(fontsize=8, loc="upper left", ncol=2)
    fig.tight_layout(); fig.savefig(os.path.join(out_dir, "hinh_do_khop.png"), dpi=180, facecolor="white"); plt.close(fig)
    # hinh 2: mat do mo phong (xe/km) theo vung x khung gio - bang mau tuan tu 1 sac
    segs = list(dict.fromkeys(r["segment"] for r in rows)); pers = [x["period"] for x in fit]
    M = np.full((len(segs), len(pers)), np.nan)
    for r in rows:
        M[segs.index(r["segment"]), pers.index(r["period"])] = r["veh_per_km"]
    fig, ax = plt.subplots(figsize=(6.8, 0.32 * len(segs) + 1.2))
    im = ax.imshow(M, cmap="Blues", aspect="auto", vmin=0)
    ax.set_xticks(range(len(pers))); ax.set_xticklabels([x["period_vi"] for x in fit], fontsize=8)
    ax.set_yticks(range(len(segs))); ax.set_yticklabels([s.replace(" - làn phía", " ·").replace(" ảnh", "") for s in segs], fontsize=7.5)
    ax.grid(False)
    for i in range(len(segs)):
        for j in range(len(pers)):
            if not np.isnan(M[i, j]):
                ax.text(j, i, f"{M[i, j]:.0f}", ha="center", va="center", fontsize=7, color="white" if M[i, j] > np.nanmax(M) * 0.55 else TXT)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02); cb.set_label("xe/km (mô phỏng)", color=TXT2)
    fig.tight_layout(); fig.savefig(os.path.join(out_dir, "hinh_mat_do.png"), dpi=180, facecolor="white"); plt.close(fig)


if __name__ == "__main__":
    main()
