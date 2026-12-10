#!/usr/bin/env python3
"""Kiem thu phan Google Maps (v11):  python test_gmaps.py"""
import csv, json, os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import gmaps_data as GD, demand as DM, camera_data as CD
import sumolib

HEAD = ["captured_at_local", "date", "time", "period", "segment", "mean_congestion_score", "traffic_level", "color_coverage_percent",
        "green_percent", "yellow_percent", "orange_percent", "red_percent", "sample_pixels", "image", "alignment_status",
        "alignment_shift_px", "alignment_inlier_ratio", "alignment_reference"]


def write_csv(path, caps):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(HEAD)
        for t, rows in caps:
            for seg, score, cov in rows:
                w.writerow([t, t[:10], t[11:19], "", seg, score, "", cov, 0, 0, 0, 0, 1000, "x.png", "unchanged", 0, "", ""])


class T(unittest.TestCase):
    def test_dedupe_frozen_frames(self):
        seg = "Phạm Ngọc Thạch"
        caps = [("2026-11-18T18:00:00+07:00", [(seg, 2.5, 20.0)]),
                ("2026-11-18T18:05:00+07:00", [(seg, 2.5, 20.0)]),      # giong het anh truoc -> bo
                ("2026-11-18T18:10:00+07:00", [(seg, 3.0, 22.0)]),
                ("2026-11-18T18:15:00+07:00", [(seg, 2.5, 20.0)])]      # giong anh cach 2 lan -> van giu (khong lien tiep)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.csv"); write_csv(p, caps)
            frames, n = GD.read_frames(p)
            self.assertEqual(n, 4); self.assertEqual(len(frames), 3)
            out = os.path.join(d, "t.json"); m = GD.import_csv(p, out)
            t = json.load(open(out, encoding="utf-8"))["targets"]["weekday"]["dusk"][seg]
            self.assertEqual(t["n"], 3); self.assertAlmostEqual(t["score"], (2.5 + 3.0 + 2.5) / 3, places=3)
            self.assertEqual(m["n_frames"], 3)
        GD._TG = None

    def test_refreshed_frames_kept_even_if_identical(self):
        seg = "Phạm Ngọc Thạch"
        caps = [("2026-12-02T00:00:00+07:00", [(seg, 1.0, 20.0)]), ("2026-12-02T00:05:00+07:00", [(seg, 1.0, 20.0)]),
                ("2026-12-02T00:10:00+07:00", [(seg, 1.0, 20.0)])]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.csv")
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f); w.writerow(HEAD)
                for k, (t, rows) in enumerate(caps):
                    for s_, sc, cov in rows:
                        w.writerow([t, t[:10], t[11:19], "", s_, sc, "", cov, 0, 0, 0, 0, 1000, f"traffic_map_{k}.png", "unchanged", 0, "", ""])
            # anh 0, 1: tien ich 2.5.0 da tai lai trang -> giu ca hai; anh 2: khong tai lai va giong anh truoc -> bo
            for k, meta in enumerate([dict(refreshedBeforeCapture=True, sameAsPreviousFrame=False),
                                      dict(refreshedBeforeCapture=True, sameAsPreviousFrame=True),
                                      dict(refreshedBeforeCapture=False, sameAsPreviousFrame=True)]):
                json.dump(meta, open(os.path.join(d, f"traffic_map_{k}.json"), "w", encoding="utf-8"))
            st = {}
            frames, n = GD.read_frames(p, stats=st)
            self.assertEqual(n, 3); self.assertEqual(len(frames), 2)
            self.assertEqual(st["fresh"], 2); self.assertEqual(st["stale_flagged"], 1)

    def test_low_coverage_dropped(self):
        seg = "Phạm Ngọc Thạch"
        caps = [("2026-11-18T12:00:00+07:00", [(seg, 4.0, 1.0)]), ("2026-11-18T12:05:00+07:00", [(seg, 2.0, 30.0)])]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.csv"); write_csv(p, caps)
            out = os.path.join(d, "t.json"); GD.import_csv(p, out)
            t = json.load(open(out, encoding="utf-8"))["targets"]["weekday"]["noon"][seg]
            self.assertEqual(t["n"], 1); self.assertEqual(t["score"], 2.0)
        GD._TG = None

    def test_ratio_class(self):
        self.assertEqual(GD.ratio_class(0.9), 1); self.assertEqual(GD.ratio_class(0.75), 1)
        self.assertEqual(GD.ratio_class(0.5), 2); self.assertEqual(GD.ratio_class(0.39), 4)

    def test_mapping_edges_exist(self):
        net = sumolib.net.readNet(os.path.join(HERE, "hcm_v10.net.xml"))
        segs = GD.segments()
        self.assertGreaterEqual(len(segs), 20)
        for s, d in segs.items():
            for e, (lo, hi) in d["edges"].items():
                L = net.getEdge(e).getLength()
                self.assertTrue(0 <= lo < hi <= L + 0.5, (s, e, lo, hi, L))

    def test_halves_are_opposite_directions(self):
        segs = GD.segments()
        for a, b in [("Alexandre - làn phía trên-trái ảnh", "Alexandre - làn phía dưới-phải ảnh"),
                     ("Hai Bà Trưng - làn phía trên-phải ảnh", "Hai Bà Trưng - làn phía dưới-trái ảnh"),
                     ("Lê Duẩn 2 - làn phía trên-trái ảnh", "Lê Duẩn 2 - làn phía dưới-phải ảnh")]:
            self.assertFalse(set(segs[a]["edges"]) & set(segs[b]["edges"]), (a, b))

    def test_gmaps_weights_fallback(self):
        # khung gio khong co ban Google -> dung luu luong camera
        self.assertEqual(DM.weights("weekday", "morning", source="gmaps"), DM.weights("weekday", "morning"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
