from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from analysis_core import (
    align_image_to_reference,
    _sample_region,
    _sample_segment,
    _traffic_class,
    Capture,
    analyze_regions,
    analyze_folder,
    load_network,
    peak_period,
    project_to_pixel,
    solve_homography,
    transform_from_capture,
    validate_region,
)


class AnalysisCoreTests(unittest.TestCase):
    def test_homography_maps_control_points(self) -> None:
        geographic = [
            (10.77, 106.69),
            (10.78, 106.69),
            (10.78, 106.70),
            (10.77, 106.70),
            (10.775, 106.695),
        ]
        pixels = [(100, 100), (100, 500), (700, 500), (700, 100), (400, 300)]
        transform, error = solve_homography(geographic, pixels)
        self.assertLess(error, 0.01)
        for coordinate, expected in zip(geographic, pixels, strict=True):
            actual = project_to_pixel(*coordinate, transform)
            self.assertAlmostEqual(actual[0], expected[0], delta=0.01)
            self.assertAlmostEqual(actual[1], expected[1], delta=0.01)

    def test_homography_rejects_collinear_points(self) -> None:
        geographic = [
            (10.770, 106.690),
            (10.772, 106.692),
            (10.774, 106.694),
            (10.776, 106.696),
        ]
        pixels = [(100, 100), (200, 200), (300, 300), (400, 400)]
        with self.assertRaises(ValueError):
            solve_homography(geographic, pixels)

    def test_capture_transform_keeps_original_calibration_error(self) -> None:
        geographic = [
            (10.77, 106.69),
            (10.78, 106.69),
            (10.78, 106.70),
            (10.77, 106.70),
        ]
        pixels = [[100, 100], [100, 500], [700, 500], [700, 100]]
        capture = Capture(
            json_path=Path("capture.json"),
            image_path=Path("capture.png"),
            metadata={
                "polygon": [list(point) for point in geographic],
                "polygonCropPixels": pixels,
                "calibrationMaxFitErrorPixels": 55.2,
            },
            captured_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
        )
        transform, error = transform_from_capture(capture)
        self.assertEqual(len(transform["matrix"]), 8)
        self.assertAlmostEqual(error, 55.2)

    def test_alignment_leaves_matching_capture_frame_unchanged(self) -> None:
        image = self._textured_reference_image()
        metadata = {
            "image": "capture.png",
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 60,
                "width": 640,
                "height": 480,
            },
            "calibrationMaxFitErrorPixels": 5.0,
        }
        reference_metadata = {
            "image": "reference.png",
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 50,
                "width": 640,
                "height": 480,
            },
            "calibrationMaxFitErrorPixels": 5.0,
        }

        result = align_image_to_reference(
            image, metadata, image, reference_metadata
        )

        self.assertEqual(result.status, "unchanged")
        self.assertLessEqual(result.max_corner_shift_px, 2)

    def test_alignment_corrects_significant_capture_drift(self) -> None:
        reference = self._textured_reference_image()
        height, width = np.asarray(reference).shape[:2]
        source_to_new = np.float32(
            [[1, 0, 0], [0, 1, 10], [0, 0, 1]]
        )
        shifted = cv2.warpPerspective(
            np.asarray(reference),
            source_to_new,
            (width, height),
            flags=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
        metadata = {
            "image": "new.png",
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 60,
                "width": width,
                "height": height,
            },
            "calibrationMaxFitErrorPixels": 12.0,
        }
        reference_metadata = {
            "image": "reference.png",
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 50,
                "width": width,
                "height": height,
            },
            "calibrationMaxFitErrorPixels": 5.0,
        }

        result = align_image_to_reference(
            Image.fromarray(shifted), metadata, reference, reference_metadata
        )

        self.assertEqual(result.status, "auto-aligned")
        self.assertAlmostEqual(result.max_corner_shift_px, 10, delta=1)
        self.assertGreater(result.inlier_ratio, 0.5)
        aligned = np.asarray(result.image)
        self.assertTrue(np.array_equal(aligned[240, 200], np.asarray(reference)[240, 200]))

    def test_alignment_rejects_unreliable_blank_images(self) -> None:
        reference = Image.new("RGBA", (640, 480), (20, 20, 20, 255))
        shifted = Image.new("RGBA", (640, 480), (30, 30, 30, 255))
        metadata = {
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 60,
                "width": 640,
                "height": 480,
            },
            "calibrationMaxFitErrorPixels": 12.0,
        }
        reference_metadata = {
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": 50,
                "width": 640,
                "height": 480,
            },
            "calibrationMaxFitErrorPixels": 5.0,
        }

        with self.assertRaisesRegex(ValueError, "đặc trưng ảnh"):
            align_image_to_reference(
                shifted, metadata, reference, reference_metadata
            )

    def test_analysis_uses_registered_pixels_for_saved_regions(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            reference = self._textured_reference_image()
            reference_path = folder / "reference.png"
            reference.save(reference_path)
            width, height = reference.size
            shifted = cv2.warpPerspective(
                np.asarray(reference),
                np.float32([[1, 0, 0], [0, 1, 10], [0, 0, 1]]),
                (width, height),
                flags=cv2.INTER_NEAREST,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(0, 0, 0, 0),
            )
            shifted_path = folder / "shifted.png"
            Image.fromarray(shifted).save(shifted_path)
            reference_metadata = self._capture_metadata(
                reference_path.name, "2026-11-10T06:00:00Z", 50, 5.0
            )
            shifted_metadata = self._capture_metadata(
                shifted_path.name, "2026-11-10T07:00:00Z", 60, 12.0
            )
            reference_json = folder / "reference.json"
            reference_json.write_text(
                json.dumps(reference_metadata), encoding="utf-8"
            )
            (folder / "shifted.json").write_text(
                json.dumps(shifted_metadata), encoding="utf-8"
            )
            reference_capture = Capture(
                json_path=reference_json,
                image_path=reference_path,
                metadata=reference_metadata,
                captured_at=datetime(2026, 11, 10, 6, tzinfo=timezone.utc),
            )

            details, _, warnings = analyze_regions(
                folder,
                {"Road": [[150, 230], [450, 230], [450, 250], [150, 250]]},
                reference_image_size=(width, height),
                reference_capture=reference_capture,
            )

        by_image = {row["image"]: row for row in details}
        self.assertEqual(by_image["shifted.png"]["alignment_status"], "auto-aligned")
        self.assertEqual(by_image["reference.png"]["alignment_status"], "reference")
        self.assertEqual(by_image["shifted.png"]["red_percent"], 100)
        self.assertTrue(any("Tự căn chỉnh shifted.png" in warning for warning in warnings))

    def test_analysis_skips_capture_from_a_different_map_view(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image = Image.new("RGBA", (40, 40), (230, 20, 20, 255))
            reference_path = folder / "reference.png"
            image.save(reference_path)
            old_path = folder / "old-view.png"
            image.save(old_path)
            map_view = [10.7795786, 106.7020978, 17.32, "z", 0, 0, 0]
            reference_metadata = {
                "capturedAt": "2026-11-10T06:00:00Z",
                "image": reference_path.name,
                "mapView": map_view,
            }
            old_metadata = {
                "capturedAt": "2026-11-10T07:00:00Z",
                "image": old_path.name,
            }
            reference_json = folder / "reference.json"
            reference_json.write_text(
                json.dumps(reference_metadata), encoding="utf-8"
            )
            (folder / "old-view.json").write_text(
                json.dumps(old_metadata), encoding="utf-8"
            )
            reference_capture = Capture(
                json_path=reference_json,
                image_path=reference_path,
                metadata=reference_metadata,
                captured_at=datetime(2026, 11, 10, 6, tzinfo=timezone.utc),
            )

            details, _, warnings = analyze_regions(
                folder,
                {"Road": [[5, 5], [35, 5], [35, 35], [5, 35]]},
                reference_image_size=(40, 40),
                reference_capture=reference_capture,
            )

        self.assertEqual({row["image"] for row in details}, {"reference.png"})
        self.assertTrue(any("camera Maps khác ảnh chuẩn" in warning for warning in warnings))

    def test_analysis_skips_capture_from_a_different_coordinate_frame(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image = Image.new("RGBA", (40, 40), (230, 20, 20, 255))
            reference_path = folder / "reference.png"
            image.save(reference_path)
            old_path = folder / "old-frame.png"
            image.save(old_path)
            reference_metadata = {
                "capturedAt": "2026-11-10T06:00:00Z",
                "image": reference_path.name,
                "coordinateFrameVersion": 3,
            }
            old_metadata = {
                "capturedAt": "2026-11-10T07:00:00Z",
                "image": old_path.name,
                "coordinateFrameVersion": 2,
            }
            reference_json = folder / "reference.json"
            reference_json.write_text(
                json.dumps(reference_metadata), encoding="utf-8"
            )
            (folder / "old-frame.json").write_text(
                json.dumps(old_metadata), encoding="utf-8"
            )
            reference_capture = Capture(
                json_path=reference_json,
                image_path=reference_path,
                metadata=reference_metadata,
                captured_at=datetime(2026, 11, 10, 6, tzinfo=timezone.utc),
            )

            details, _, warnings = analyze_regions(
                folder,
                {"Road": [[5, 5], [35, 5], [35, 35], [5, 35]]},
                reference_image_size=(40, 40),
                reference_capture=reference_capture,
            )

        self.assertEqual({row["image"] for row in details}, {"reference.png"})
        self.assertTrue(any("định dạng khung ảnh" in warning for warning in warnings))

    def test_peak_periods_use_vietnam_local_clock(self) -> None:
        cases = [
            (datetime(2026, 11, 10, 7, 0), "Cao điểm sáng"),
            (datetime(2026, 11, 10, 9, 0), "Giờ thường"),
            (datetime(2026, 11, 10, 11, 29), "Giờ thường"),
            (datetime(2026, 11, 10, 11, 30), "Cao điểm trưa"),
            (datetime(2026, 11, 10, 13, 30), "Giờ thường"),
            (datetime(2026, 11, 10, 17, 0), "Cao điểm chiều"),
            (datetime(2026, 11, 10, 19, 0), "Giờ thường"),
        ]
        for moment, expected in cases:
            with self.subTest(moment=moment):
                self.assertEqual(peak_period(moment), expected)

    def test_google_traffic_color_classes(self) -> None:
        self.assertEqual(_traffic_class(np.array([52, 168, 83])), 1)
        self.assertEqual(_traffic_class(np.array([251, 188, 4])), 2)
        self.assertEqual(_traffic_class(np.array([251, 140, 0])), 3)
        self.assertEqual(_traffic_class(np.array([234, 67, 53])), 4)
        self.assertEqual(_traffic_class(np.array([120, 120, 120])), 0)

    def test_samples_synthetic_traffic_line(self) -> None:
        pixels = np.zeros((32, 90, 4), dtype=np.uint8)
        pixels[13:18, 8:82] = [234, 67, 53, 255]
        score, coverage, count = _sample_segment(
            pixels, [[(8.0, 15.0), (81.0, 15.0)]]
        )
        self.assertEqual(score, 4.0)
        self.assertGreater(coverage, 0.9)
        self.assertGreater(count, 20)

    def test_samples_four_point_region_and_reports_color_distribution(self) -> None:
        pixels = np.zeros((32, 32, 4), dtype=np.uint8)
        pixels[4:28, 4:28] = [234, 67, 53, 255]
        score, coverage, count, distribution = _sample_region(
            pixels, [[4, 4], [4, 27], [27, 27], [27, 4]]
        )
        self.assertEqual(score, 4.0)
        self.assertEqual(coverage, 1.0)
        self.assertEqual(count, 529)
        self.assertEqual(distribution[4], 100.0)
        self.assertEqual(distribution[1], 0.0)

    def test_region_rejects_self_intersecting_points(self) -> None:
        with self.assertRaises(ValueError):
            validate_region([[2, 2], [20, 20], [2, 20], [20, 2]])

    def test_analyze_regions_uses_image_pixels_and_capture_time(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image_path = folder / "morning.png"
            pixels = np.zeros((40, 40, 4), dtype=np.uint8)
            pixels[5:35, 5:35] = [52, 168, 83, 255]
            Image.fromarray(pixels).save(image_path)
            metadata = {
                "capturedAt": "2026-11-10T00:00:00Z",
                "image": image_path.name,
            }
            (folder / "morning.json").write_text(
                json.dumps(metadata), encoding="utf-8"
            )
            regions: dict[str, list[list[float]]] = {
                "Test road": [[5, 5], [5, 34], [34, 34], [34, 5]]
            }
            details, summary, warnings = analyze_regions(
                folder,
                regions,
                reference_image_size=(40, 40),
                reference_capture=None,
            )

        self.assertEqual(warnings, [])
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["period"], "Cao điểm sáng")
        self.assertEqual(details[0]["traffic_level"], "Thông thoáng")
        self.assertEqual(details[0]["green_percent"], 100.0)
        self.assertEqual(details[0]["segment"], "Test road")
        summary_by_period = {row["period"]: row for row in summary}
        self.assertEqual(
            summary_by_period["Cao điểm sáng"]["usable_capture_count"], 1
        )
        self.assertEqual(
            summary_by_period["Giờ thường"]["average_traffic_level"], "Chưa có ảnh"
        )

    def test_loads_project_sumo_network(self) -> None:
        network_path = self._network_path()
        if not network_path.is_file():
            self.skipTest("Project SUMO network is not present.")
        network = load_network(network_path)
        self.assertGreater(len(network.edges), 20)
        self.assertIn("E1", network.edges)
        self.assertTrue(all(len(edge.shape) >= 2 for edge in network.edges.values()))
        latitude, longitude = network.edges["E1"].shape[0]
        self.assertTrue(10.77 < latitude < 10.79)
        self.assertTrue(106.69 < longitude < 106.71)

    def test_summary_reports_peak_periods_without_captures(self) -> None:
        network_path = self._network_path()
        if not network_path.is_file():
            self.skipTest("Project SUMO network is not present.")
        network = load_network(network_path)
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            image_path = folder / "capture.png"
            Image.new("RGBA", (200, 200), (0, 0, 0, 255)).save(image_path)
            metadata = {
                "capturedAt": "2026-11-10T07:00:00Z",
                "image": image_path.name,
                "polygon": [
                    [10.77, 106.69],
                    [10.79, 106.69],
                    [10.79, 106.71],
                    [10.77, 106.71],
                ],
                "polygonCropPixels": [[0, 0], [0, 199], [199, 199], [199, 0]],
                "calibrationMaxFitErrorPixels": 0,
            }
            (folder / "capture.json").write_text(
                json.dumps(metadata), encoding="utf-8"
            )
            details, summary, warnings = analyze_folder(
                network, folder, {"Test segment": ["E1"]}
            )
        self.assertEqual(len(details), 1)
        self.assertEqual(warnings, [])
        by_period = {row["period"]: row for row in summary}
        self.assertEqual(by_period["Cao điểm sáng"]["capture_count"], 0)
        self.assertEqual(by_period["Giờ thường"]["capture_count"], 1)
        self.assertEqual(by_period["Cao điểm sáng"]["average_traffic_level"], "Chưa có ảnh")
        self.assertEqual(
            by_period["Giờ thường"]["average_traffic_level"], "Không đủ dữ liệu"
        )

    @staticmethod
    def _network_path() -> Path:
        return (
            Path(__file__).resolve().parents[2]
            / "mo_phong_v8"
            / "hcm_v6.net.xml"
        )

    @staticmethod
    def _textured_reference_image() -> Image.Image:
        width, height = 640, 480
        pixels = np.full((height, width, 4), (70, 70, 70, 255), dtype=np.uint8)
        rng = np.random.default_rng(42)
        for x, y, shade in zip(
            rng.integers(10, width - 10, size=180),
            rng.integers(10, height - 10, size=180),
            rng.integers(100, 240, size=180),
            strict=True,
        ):
            shade_value = int(shade)
            cv2.circle(
                pixels,
                (int(x), int(y)),
                3,
                (shade_value, shade_value, shade_value, 255),
                -1,
            )
        pixels[230:250, 100:500] = (230, 20, 20, 255)
        return Image.fromarray(pixels)

    @staticmethod
    def _capture_metadata(
        image_name: str, captured_at: str, top: int, fit_error: float
    ) -> dict[str, object]:
        return {
            "capturedAt": captured_at,
            "image": image_name,
            "cropBoundsInSourcePixels": {
                "left": 100,
                "top": top,
                "width": 640,
                "height": 480,
            },
            "calibrationMaxFitErrorPixels": fit_error,
        }


if __name__ == "__main__":
    unittest.main()
