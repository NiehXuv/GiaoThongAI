from __future__ import annotations

import queue
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from analysis_core import Capture
from traffic_analyzer import TrafficAnalyzer


class TrafficAnalyzerReferenceTests(unittest.TestCase):
    def test_explicit_reference_image_overrides_reference_capture_flag(self) -> None:
        analyzer = TrafficAnalyzer.__new__(TrafficAnalyzer)
        analyzer.project_state = {
            "referenceImage": "selected.png",
            "referenceCameraPresetVersion": 3,
            "referenceCoordinateFrameVersion": 3,
        }
        selected = Capture(
            json_path=Path("selected.json"),
            image_path=Path("selected.png"),
            metadata={
                "cameraPresetVersion": 3,
                "coordinateFrameVersion": 3,
                "isReferenceCapture": False,
            },
            captured_at=datetime(2026, 11, 17, tzinfo=timezone.utc),
        )
        extension_reference = Capture(
            json_path=Path("extension-reference.json"),
            image_path=Path("extension-reference.png"),
            metadata={
                "cameraPresetVersion": 3,
                "coordinateFrameVersion": 3,
                "isReferenceCapture": True,
            },
            captured_at=datetime(2026, 11, 16, tzinfo=timezone.utc),
        )

        reference = analyzer._resolve_reference_capture(
            [extension_reference, selected]
        )

        self.assertIs(reference, selected)

    def test_newer_reference_capture_replaces_configured_reference(self) -> None:
        analyzer = TrafficAnalyzer.__new__(TrafficAnalyzer)
        analyzer.project_state = {
            "referenceImage": "older.png",
            "referenceCameraPresetVersion": 3,
            "referenceCoordinateFrameVersion": 3,
        }
        older_configured = Capture(
            json_path=Path("older.json"),
            image_path=Path("older.png"),
            metadata={
                "cameraPresetVersion": 3,
                "coordinateFrameVersion": 3,
                "isReferenceCapture": False,
            },
            captured_at=datetime(2026, 11, 17, 13, 23, tzinfo=timezone.utc),
        )
        new_reference = Capture(
            json_path=Path("new-reference.json"),
            image_path=Path("new-reference.png"),
            metadata={
                "cameraPresetVersion": 3,
                "coordinateFrameVersion": 3,
                "isReferenceCapture": True,
            },
            captured_at=datetime(2026, 11, 17, 13, 32, tzinfo=timezone.utc),
        )

        reference = analyzer._resolve_reference_capture(
            [older_configured, new_reference]
        )

        self.assertIs(reference, new_reference)


class TrafficAnalyzerBackgroundAnalysisTests(unittest.TestCase):
    def test_analysis_runs_without_blocking_the_caller(self) -> None:
        analyzer = TrafficAnalyzer.__new__(TrafficAnalyzer)
        analyzer.regions = {
            "new road": [[0, 0], [20, 0], [20, 20], [0, 20]]
        }
        analyzer.capture_folder = Path("captures")
        analyzer.reference_image_size = (20, 20)
        analyzer.reference_capture = None
        analyzer._analysis_results = queue.Queue()
        analyzer._analysis_in_progress = False
        analyzer._analyzed_capture_files = {}
        analyzer._analyzed_regions_signature = None
        analyzer.status_var = _StatusVar()
        analyzer._save_project = lambda: None
        analyzer._capture_file_fingerprints = lambda: {}

        analysis_started = threading.Event()
        allow_analysis_to_finish = threading.Event()
        analysis_arguments: dict[str, object] = {}

        def slow_analysis(**_kwargs: object) -> tuple[list, list, list]:
            analysis_arguments.update(_kwargs)
            analysis_started.set()
            if not allow_analysis_to_finish.wait(timeout=2):
                raise TimeoutError("Test did not release background analysis.")
            return [], [], []

        try:
            with patch("traffic_analyzer.analyze_regions", side_effect=slow_analysis):
                with patch(
                    "traffic_analyzer.write_analysis_csvs",
                    return_value=(Path("details.csv"), Path("summary.csv")),
                ):
                    started = analyzer._run_analysis(show_dialog=False)
                    self.assertTrue(started)
                    self.assertTrue(analysis_started.wait(timeout=1))
                    self.assertTrue(analyzer._analysis_in_progress)
                    allow_analysis_to_finish.set()
                    result = analyzer._analysis_results.get(timeout=2)
        finally:
            allow_analysis_to_finish.set()

        self.assertTrue(result["success"])
        self.assertEqual(
            set(analysis_arguments),
            {
                "folder",
                "regions",
                "reference_image_size",
                "reference_capture",
            },
        )
        analyzer._finish_analysis(result)
        self.assertFalse(analyzer._analysis_in_progress)


class _StatusVar:
    def set(self, value: str) -> None:
        self.value = value


if __name__ == "__main__":
    unittest.main()
