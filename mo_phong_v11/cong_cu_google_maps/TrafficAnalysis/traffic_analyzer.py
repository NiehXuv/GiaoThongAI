from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from PIL import Image, ImageTk

from analysis_core import (
    Capture,
    align_image_to_reference,
    analyze_regions,
    capture_view_matches_reference,
    read_capture,
    validate_region,
    write_analysis_csvs,
)


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CAPTURE_FOLDER = APP_DIR.parent / "data" / "GoogleMapsTraffic"
PROJECT_PATH = APP_DIR / "traffic_segments.json"
BACKGROUND = "#111820"
REGION_COLORS = ("#ffda45", "#38d996", "#64a8ff", "#ff8b5c", "#d084ff")
AUTO_REFRESH_MS = 5000


class TrafficAnalyzer:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Google Maps Traffic Analyzer")
        self.root.geometry("1450x900")
        self.root.minsize(1000, 650)

        self.project_state = self._load_project_state()
        self.capture_folder = DEFAULT_CAPTURE_FOLDER
        self.captures: list[Capture] = []
        self.capture: Capture | None = None
        self.reference_capture: Capture | None = None
        self._alignment_ok = True
        self.image: Image.Image | None = None
        self.tk_image: ImageTk.PhotoImage | None = None
        self.image_size: tuple[int, int] | None = None
        saved_reference_size = self.project_state.get("referenceImageSize")
        self.reference_image_size = (
            (int(saved_reference_size[0]), int(saved_reference_size[1]))
            if isinstance(saved_reference_size, list)
            and len(saved_reference_size) == 2
            else None
        )
        self.regions: dict[str, list[list[float]]] = {}
        self.current_region: str | None = None
        self.pending_points: list[list[float]] = []
        self._observed_capture_files: dict[Path, tuple[int, int, int, int]] = {}
        self._analyzed_capture_files: dict[Path, tuple[int, int, int, int]] = {}
        self._analyzed_regions_signature: str | None = None
        self._analysis_results: queue.Queue[dict[str, Any]] = queue.Queue()
        self._analysis_in_progress = False
        self.scale = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0

        self.folder_var = tk.StringVar(value=str(DEFAULT_CAPTURE_FOLDER))
        self.capture_var = tk.StringVar()
        self.region_name_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Chọn thư mục ảnh rồi đánh dấu đoạn đường.")
        self._build_ui()
        self._load_regions()
        self.canvas.bind("<Configure>", self.on_canvas_resize)
        if DEFAULT_CAPTURE_FOLDER.is_dir():
            self.load_sources(show_errors=False)
        self.root.after(AUTO_REFRESH_MS, self._poll_capture_folder)
        self.root.after(100, self._poll_analysis_results)

    def _load_project_state(self) -> dict[str, Any]:
        if not PROJECT_PATH.is_file():
            return {}
        try:
            data = json.loads(PROJECT_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Cấu hình project phải là một object JSON.")
            if not isinstance(data.get("regions", {}), dict):
                raise ValueError("Danh sách vùng phân tích trong project không hợp lệ.")
            return data
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            messagebox.showwarning(
                "Không đọc được cấu hình",
                f"Không đọc được {PROJECT_PATH.name}: {exc}",
            )
            return {}

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill="both", expand=True)

        paths = ttk.LabelFrame(outer, text="Nguồn ảnh PNG + JSON", padding=8)
        paths.pack(fill="x")
        ttk.Entry(paths, textvariable=self.folder_var, state="readonly").pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(paths, text="Tải / làm mới", command=self.load_sources).pack(
            side="left", padx=(6, 0)
        )

        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(8, 0))
        panel = ttk.Frame(body, width=320, padding=(0, 0, 8, 0))
        image_panel = ttk.Frame(body)
        body.add(panel, weight=0)
        body.add(image_panel, weight=1)
        panel.pack_propagate(False)

        captures_frame = ttk.LabelFrame(panel, text="Ảnh để đánh dấu", padding=7)
        captures_frame.pack(fill="x", pady=(0, 8))
        self.capture_combo = ttk.Combobox(
            captures_frame, textvariable=self.capture_var, state="readonly"
        )
        self.capture_combo.pack(fill="x")
        self.capture_combo.bind("<<ComboboxSelected>>", self.on_capture_changed)
        self.image_info = ttk.Label(
            captures_frame, text="Chưa tải ảnh.", wraplength=295
        )
        self.image_info.pack(fill="x", pady=(5, 0))

        regions_frame = ttk.LabelFrame(panel, text="Đoạn đường cần phân tích", padding=7)
        regions_frame.pack(fill="both", expand=True)
        ttk.Label(
            regions_frame,
            text=(
                "Tạo tên đoạn, chọn đoạn, rồi nhấp lần lượt 4 góc bao quanh đoạn "
                "đường trên ảnh. Nhấp theo thứ tự quanh vùng, không bắt chéo."
            ),
            wraplength=295,
        ).pack(anchor="w")
        create_row = ttk.Frame(regions_frame)
        create_row.pack(fill="x", pady=(6, 4))
        ttk.Entry(create_row, textvariable=self.region_name_var).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(create_row, text="Tạo đoạn", command=self.create_region).pack(
            side="left", padx=(5, 0)
        )
        self.region_list = tk.Listbox(
            regions_frame, height=8, exportselection=False
        )
        self.region_list.pack(fill="both", expand=True)
        self.region_list.bind("<<ListboxSelect>>", self.on_region_selected)
        points_row = ttk.Frame(regions_frame)
        points_row.pack(fill="x", pady=(5, 0))
        ttk.Button(
            points_row, text="Hoàn tác điểm", command=self.undo_point
        ).pack(side="left")
        ttk.Button(
            points_row, text="Xóa đoạn", command=self.delete_region
        ).pack(side="left", padx=(5, 0))
        self.points_info = ttk.Label(regions_frame, text="Chưa chọn đoạn.")
        self.points_info.pack(anchor="w", pady=(5, 0))
        ttk.Button(
            regions_frame,
            text="Phân tích tất cả ảnh và xuất CSV",
            command=self.run_analysis,
        ).pack(fill="x", pady=(9, 0))

        ttk.Label(
            image_panel,
            text=(
                "Nhấp bốn góc của từng đoạn đường theo thứ tự quanh vùng. "
                "Ảnh mới trong thư mục cố định sẽ được phân tích tự động."
            ),
        ).pack(anchor="w", pady=(0, 5))
        self.canvas = tk.Canvas(
            image_panel,
            background=BACKGROUND,
            highlightthickness=1,
            highlightbackground="#46515e",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self.on_map_click)
        ttk.Label(outer, textvariable=self.status_var, anchor="w").pack(
            fill="x", pady=(6, 0)
        )

    def _load_regions(self) -> None:
        saved = self.project_state.get("regions", {})
        self.regions = {}
        for name, points in saved.items():
            if not isinstance(name, str) or not isinstance(points, list):
                continue
            try:
                validate_region(points)
            except (TypeError, ValueError):
                continue
            self.regions[name] = [
                [float(point[0]), float(point[1])] for point in points
            ]
        self.refresh_regions()

    def _save_project(self) -> None:
        awaiting_new_reference = (
            self.project_state.get("referenceCameraPresetVersion") is not None
        )
        self.project_state.update(
            {
                "captureFolder": self.folder_var.get(),
                "regions": self.regions,
                "referenceImage": (
                    self.reference_capture.image_path.name
                    if self.reference_capture
                    else (
                        None
                        if awaiting_new_reference
                        else self.project_state.get("referenceImage")
                    )
                ),
                "referenceImageSize": (
                    list(self.reference_image_size)
                    if self.reference_image_size
                    else None
                ),
            }
        )
        PROJECT_PATH.write_text(
            json.dumps(self.project_state, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def load_sources(self, show_errors: bool = True) -> None:
        try:
            folder = DEFAULT_CAPTURE_FOLDER
            self.folder_var.set(str(folder))
            if not folder.is_dir():
                raise FileNotFoundError(f"Không tìm thấy thư mục ảnh: {folder}")
            captures: list[Capture] = []
            errors: list[str] = []
            for json_path in sorted(folder.glob("*.json")):
                try:
                    captures.append(read_capture(json_path))
                except (KeyError, ValueError, OSError, FileNotFoundError) as exc:
                    errors.append(f"{json_path.name}: {exc}")
            if not captures:
                raise FileNotFoundError("Không tìm thấy cặp JSON + PNG hợp lệ.")
            captures.sort(key=lambda capture: capture.captured_at)
            self.capture_folder = folder
            self.captures = captures
            self.capture_combo["values"] = [
                capture.json_path.name for capture in captures
            ]
            self.reference_capture = self._resolve_reference_capture(captures)
            if self.reference_capture:
                with Image.open(self.reference_capture.image_path) as reference_image:
                    self.reference_image_size = reference_image.size
            elif self.project_state.get("referenceCameraPresetVersion") is not None:
                self.reference_image_size = None
            elif self.reference_image_size is None:
                with Image.open(captures[-1].image_path) as latest_image:
                    self.reference_image_size = latest_image.size
            if self.reference_capture:
                self.project_state["referenceImage"] = (
                    self.reference_capture.image_path.name
                )
            elif (
                self.project_state.get("referenceCameraPresetVersion") is not None
            ):
                self.project_state["referenceImage"] = None
            self.capture_combo.current(len(captures) - 1)
            self.capture_var.set(captures[-1].json_path.name)
            self.open_capture(captures[-1])
            self.status_var.set(
                f"Đã tải {len(captures)} ảnh. "
                f"{len(errors)} JSON không hợp lệ bị bỏ qua."
                if errors
                else f"Đã tải {len(captures)} ảnh."
            )
            self.redraw()
        except Exception as exc:
            self.status_var.set(str(exc))
            if show_errors:
                messagebox.showerror("Không tải được dữ liệu", str(exc))

    def _resolve_reference_capture(
        self, captures: list[Capture]
    ) -> Capture | None:
        expected_camera_version = self.project_state.get(
            "referenceCameraPresetVersion"
        )
        expected_frame_version = self.project_state.get(
            "referenceCoordinateFrameVersion"
        )
        if expected_camera_version is not None:
            configured_name = self.project_state.get("referenceImage")
            configured_capture = next(
                (
                    capture
                    for capture in captures
                    if capture.image_path.name == Path(str(configured_name)).name
                    and capture.metadata.get("cameraPresetVersion")
                    == expected_camera_version
                    and (
                        expected_frame_version is None
                        or capture.metadata.get("coordinateFrameVersion")
                        == expected_frame_version
                    )
                ),
                None,
            )
            matching_reference_captures = [
                capture
                for capture in captures
                if capture.metadata.get("isReferenceCapture", False)
                and capture.metadata.get("cameraPresetVersion")
                == expected_camera_version
                and (
                    expected_frame_version is None
                    or capture.metadata.get("coordinateFrameVersion")
                    == expected_frame_version
                )
            ]
            latest_reference_capture = max(
                matching_reference_captures,
                key=lambda capture: capture.captured_at,
                default=None,
            )
            if configured_capture and (
                latest_reference_capture is None
                or configured_capture.captured_at
                >= latest_reference_capture.captured_at
            ):
                return configured_capture
            return latest_reference_capture

        configured_name = self.project_state.get("referenceImage")
        if isinstance(configured_name, str):
            configured_capture = next(
                (
                    capture
                    for capture in captures
                    if capture.image_path.name == Path(configured_name).name
                ),
                None,
            )
            if configured_capture:
                return configured_capture

        if self.regions and PROJECT_PATH.is_file():
            config_time = datetime.fromtimestamp(
                PROJECT_PATH.stat().st_mtime
            ).astimezone(captures[0].captured_at.tzinfo)
            earlier_captures = [
                capture
                for capture in captures
                if capture.captured_at <= config_time
                and not capture.metadata.get("isReferenceCapture", False)
            ]
            if earlier_captures:
                return earlier_captures[-1]
        return captures[-1]

    def _capture_file_fingerprints(
        self,
    ) -> dict[Path, tuple[int, int, int, int]]:
        fingerprints: dict[Path, tuple[int, int, int, int]] = {}
        for json_path in DEFAULT_CAPTURE_FOLDER.glob("*.json"):
            image_path = json_path.with_suffix(".png")
            try:
                json_stat = json_path.stat()
                image_stat = image_path.stat()
            except FileNotFoundError:
                continue
            fingerprints[json_path] = (
                json_stat.st_size,
                json_stat.st_mtime_ns,
                image_stat.st_size,
                image_stat.st_mtime_ns,
            )
        return fingerprints

    def _poll_capture_folder(self) -> None:
        try:
            if not DEFAULT_CAPTURE_FOLDER.is_dir():
                self.status_var.set(
                    f"Chưa tìm thấy thư mục ảnh: {DEFAULT_CAPTURE_FOLDER}"
                )
                return
            current_fingerprints = self._capture_file_fingerprints()
            stable_fingerprints = {
                path: fingerprint
                for path, fingerprint in current_fingerprints.items()
                if self._observed_capture_files.get(path) == fingerprint
            }
            self._observed_capture_files = current_fingerprints

            visible_names = {
                capture.json_path.name for capture in self.captures
            }
            disk_names = {path.name for path in current_fingerprints}
            if visible_names != disk_names:
                self.load_sources(show_errors=False)

            completed_regions = {
                name: points for name, points in self.regions.items() if len(points) == 4
            }
            if completed_regions:
                regions_signature = json.dumps(
                    completed_regions, sort_keys=True, ensure_ascii=False
                )
                has_new_capture = any(
                    self._analyzed_capture_files.get(path) != fingerprint
                    for path, fingerprint in stable_fingerprints.items()
                )
                regions_changed = (
                    regions_signature != self._analyzed_regions_signature
                )
                if (
                    not self._analysis_in_progress
                    and (has_new_capture or (regions_changed and stable_fingerprints))
                ):
                    self._run_analysis(
                        show_dialog=False,
                        analyzed_capture_files=stable_fingerprints,
                        regions_signature=regions_signature,
                    )
        except (OSError, ValueError) as exc:
            self.status_var.set(f"Lỗi theo dõi thư mục ảnh: {exc}")
        finally:
            self.root.after(AUTO_REFRESH_MS, self._poll_capture_folder)

    def _poll_analysis_results(self) -> None:
        while True:
            try:
                result = self._analysis_results.get_nowait()
            except queue.Empty:
                break
            self._finish_analysis(result)
        self.root.after(100, self._poll_analysis_results)

    def open_capture(self, capture: Capture) -> None:
        self.capture = capture
        with Image.open(capture.image_path) as source:
            original = source.convert("RGBA")
        self._alignment_ok = True
        alignment_note = ""
        if self.reference_capture is not None:
            if not capture_view_matches_reference(
                capture.metadata, self.reference_capture.metadata
            ):
                self.image = original
                self._alignment_ok = False
                alignment_note = " | Khác camera với ảnh chuẩn; đã bỏ qua"
            else:
                try:
                    with Image.open(self.reference_capture.image_path) as source:
                        reference_image = source.convert("RGBA")
                    alignment = align_image_to_reference(
                        original,
                        capture.metadata,
                        reference_image,
                        self.reference_capture.metadata,
                    )
                    self.image = alignment.image
                    if alignment.status == "auto-aligned":
                        alignment_note = (
                            f" | Tự căn chỉnh {alignment.max_corner_shift_px:.1f}px"
                        )
                    elif alignment.status == "reference":
                        alignment_note = " | Ảnh chuẩn"
                    else:
                        alignment_note = " | Khung khớp"
                except ValueError as exc:
                    self.image = original
                    self._alignment_ok = False
                    alignment_note = f" | Không khớp ảnh chuẩn: {exc}"
        elif (
            self.project_state.get("referenceCameraPresetVersion") is not None
        ):
            self.image = original
            self._alignment_ok = False
            alignment_note = " | Đang chờ ảnh chuẩn từ camera mới"
        else:
            self.image = original
        self.image_size = self.image.size
        size_warning = (
            ""
            if self.reference_image_size is None
            or self.image_size == self.reference_image_size
            else (
                f" | Khác cỡ tham chiếu "
                f"{self.reference_image_size[0]}×{self.reference_image_size[1]}"
            )
        )
        self.image_info.configure(
            text=(
                f"{capture.captured_at:%Y-%m-%d %H:%M:%S} "
                f"| {self.image.width} × {self.image.height} px"
                f"{size_warning}{alignment_note}"
            )
        )
        self._save_project()

    def on_capture_changed(self, event: tk.Event) -> None:
        if event.widget is not self.capture_combo:
            return
        selected = self.capture_var.get()
        capture = next(
            (item for item in self.captures if item.json_path.name == selected), None
        )
        if capture:
            self.open_capture(capture)
            self.redraw()

    def create_region(self) -> None:
        name = self.region_name_var.get().strip()
        if not name:
            self.status_var.set("Nhập tên đoạn đường trước.")
            return
        if name in self.regions:
            self.status_var.set("Tên đoạn này đã tồn tại; hãy chọn tên khác.")
            return
        self.regions[name] = []
        self.pending_points = []
        self.current_region = name
        self.region_name_var.set("")
        self.refresh_regions()
        self._save_project()
        self.status_var.set(f"Đang đánh dấu {name}: nhấp góc 1/4 trên ảnh.")

    def refresh_regions(self) -> None:
        self.region_list.delete(0, tk.END)
        names = sorted(self.regions)
        for name in names:
            count = len(self.regions[name])
            state = "đã đánh dấu" if count == 4 else f"{count}/4 điểm"
            self.region_list.insert(tk.END, f"{name} — {state}")
        if self.current_region in names:
            index = names.index(self.current_region)
            self.region_list.selection_set(index)
            self.region_list.activate(index)
        self._update_points_info()
        self.redraw()

    def on_region_selected(self, event: tk.Event) -> None:
        if event.widget is not self.region_list:
            return
        selected = self.region_list.curselection()
        if not selected:
            return
        name = sorted(self.regions)[selected[0]]
        if self.current_region != name:
            self.current_region = name
            points = self.regions[name]
            self.pending_points = points.copy() if len(points) < 4 else []
            self._update_points_info()
            self.redraw()

    def _update_points_info(self) -> None:
        if not self.current_region:
            self.points_info.configure(text="Chưa chọn đoạn.")
            return
        count = len(self.regions.get(self.current_region, []))
        self.points_info.configure(
            text=(
                f"{self.current_region}: "
                f"{'đã hoàn tất 4/4 điểm' if count == 4 else f'{count}/4 điểm'}"
            )
        )

    def undo_point(self) -> None:
        if not self.current_region:
            return
        points = self.regions.get(self.current_region, [])
        if len(points) == 4:
            points.pop()
            self.pending_points = points.copy()
        elif self.pending_points:
            self.pending_points.pop()
            self.regions[self.current_region] = self.pending_points.copy()
        else:
            self.status_var.set("Không còn điểm nào để hoàn tác.")
            return
        self._save_project()
        self.refresh_regions()
        self.status_var.set("Đã hoàn tác điểm cuối. Có thể nhấp lại.")

    def delete_region(self) -> None:
        if not self.current_region:
            self.status_var.set("Chọn đoạn cần xóa trước.")
            return
        name = self.current_region
        del self.regions[name]
        self.current_region = None
        self.pending_points = []
        self._save_project()
        self.refresh_regions()
        self.status_var.set(f"Đã xóa đoạn {name}.")

    def on_map_click(self, event: tk.Event) -> None:
        if not self.image:
            return
        if not self._alignment_ok:
            self.status_var.set(
                "Không thể đánh dấu trên ảnh chưa khớp với ảnh chuẩn."
            )
            return
        if self.image.size != self.reference_image_size:
            self.status_var.set(
                "Ảnh này khác kích thước tham chiếu; chọn ảnh cùng kích thước để đánh dấu."
            )
            return
        image_x = (event.x - self.offset_x) / self.scale
        image_y = (event.y - self.offset_y) / self.scale
        if not (0 <= image_x < self.image.width and 0 <= image_y < self.image.height):
            return
        if not self.current_region:
            self.status_var.set("Tạo hoặc chọn một đoạn trước khi nhấp ảnh.")
            return
        current = self.regions[self.current_region]
        if len(current) == 4:
            self.status_var.set("Đoạn đã đủ 4 điểm. Hoàn tác điểm cuối để sửa.")
            return
        point = [round(image_x, 2), round(image_y, 2)]
        candidate = [*current, point]
        if len(candidate) == 4:
            try:
                validate_region(candidate)
            except ValueError as exc:
                self.status_var.set(str(exc))
                return
            self.regions[self.current_region] = candidate
            self.pending_points = []
            self._save_project()
            self.refresh_regions()
            self.status_var.set(
                f"Đã lưu đoạn {self.current_region} với 4 tọa độ."
            )
            return
        self.regions[self.current_region] = candidate
        self.pending_points = candidate.copy()
        self._save_project()
        self.refresh_regions()
        self.status_var.set(
            f"{self.current_region}: đã đánh dấu điểm {len(candidate)}/4."
        )

    def on_canvas_resize(self, event: tk.Event) -> None:
        if event.widget is self.canvas:
            self.redraw()

    def redraw(self) -> None:
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("all")
        if not self.image:
            return
        canvas_width = max(self.canvas.winfo_width(), 2)
        canvas_height = max(self.canvas.winfo_height(), 2)
        self.scale = min(
            (canvas_width - 24) / self.image.width,
            (canvas_height - 24) / self.image.height,
            1.0,
        )
        self.scale = max(self.scale, 0.1)
        display_width = max(1, round(self.image.width * self.scale))
        display_height = max(1, round(self.image.height * self.scale))
        self.offset_x = (canvas_width - display_width) / 2
        self.offset_y = (canvas_height - display_height) / 2
        self.tk_image = ImageTk.PhotoImage(
            self.image.resize(
                (display_width, display_height), Image.Resampling.LANCZOS
            )
        )
        self.canvas.create_image(
            self.offset_x, self.offset_y, image=self.tk_image, anchor="nw"
        )
        if not self._alignment_ok:
            self.canvas.create_text(
                canvas_width / 2,
                24,
                text="Không thể căn chỉnh ảnh; vùng phân tích đã ẩn để tránh đánh dấu sai.",
                fill="#ff6b6b",
                font=("Segoe UI", 11, "bold"),
            )
            return
        for index, name in enumerate(sorted(self.regions)):
            points = self.regions[name]
            if not points:
                continue
            color = REGION_COLORS[index % len(REGION_COLORS)]
            canvas_points = [
                coordinate
                for x, y in points
                for coordinate in (
                    self.offset_x + x * self.scale,
                    self.offset_y + y * self.scale,
                )
            ]
            if len(points) == 4:
                self.canvas.create_polygon(
                    *canvas_points,
                    fill=color,
                    stipple="gray25",
                    outline=color,
                    width=2,
                )
                self.canvas.create_text(
                    sum(canvas_points[::2]) / 4,
                    sum(canvas_points[1::2]) / 4,
                    text=name,
                    fill="white",
                    font=("Segoe UI", 10, "bold"),
                )
            elif len(points) > 1:
                self.canvas.create_line(*canvas_points, fill=color, width=2)
            for point_index, (x, y) in enumerate(points, start=1):
                cx = self.offset_x + x * self.scale
                cy = self.offset_y + y * self.scale
                self.canvas.create_oval(
                    cx - 7,
                    cy - 7,
                    cx + 7,
                    cy + 7,
                    fill=color,
                    outline="white",
                    width=1,
                )
                self.canvas.create_text(
                    cx,
                    cy,
                    text=str(point_index),
                    fill="#111820",
                    font=("Segoe UI", 8, "bold"),
                )

    def run_analysis(self) -> None:
        self._run_analysis(show_dialog=True)

    def _run_analysis(
        self,
        show_dialog: bool,
        analyzed_capture_files: dict[Path, tuple[int, int, int, int]] | None = None,
        regions_signature: str | None = None,
    ) -> bool:
        completed_regions = {
            name: [point.copy() for point in points]
            for name, points in self.regions.items()
            if len(points) == 4
        }
        if not completed_regions:
            self.status_var.set("Hãy đánh dấu đủ 4 tọa độ cho ít nhất một đoạn.")
            return False
        if self._analysis_in_progress:
            self.status_var.set(
                "Đang phân tích ảnh; hãy đợi hoàn tất trước khi chạy lại."
            )
            return False
        try:
            self._save_project()
            capture_files = (
                analyzed_capture_files
                if analyzed_capture_files is not None
                else self._capture_file_fingerprints()
            )
            if regions_signature is None:
                regions_signature = json.dumps(
                    completed_regions, sort_keys=True, ensure_ascii=False
                )
            request = {
                "folder": self.capture_folder,
                "regions": completed_regions,
                "reference_image_size": self.reference_image_size,
                "reference_capture": self.reference_capture,
                "capture_files": capture_files.copy(),
                "regions_signature": regions_signature,
                "show_dialog": show_dialog,
            }
            self._analysis_in_progress = True
            self.status_var.set(
                f"Đang phân tích ảnh cho {len(completed_regions)} đoạn; "
                "giao diện vẫn hoạt động."
            )
            threading.Thread(
                target=self._analyze_in_background,
                args=(request,),
                name="traffic-image-analysis",
                daemon=True,
            ).start()
            return True
        except Exception as exc:
            self._analysis_in_progress = False
            self.status_var.set(str(exc))
            if show_dialog:
                messagebox.showerror("Không phân tích được", str(exc))
            return False

    def _analyze_in_background(self, request: dict[str, Any]) -> None:
        try:
            details, summary, warnings = analyze_regions(
                folder=request["folder"],
                regions=request["regions"],
                reference_image_size=request["reference_image_size"],
                reference_capture=request["reference_capture"],
            )
            output_folder = request["folder"] / "analysis_output"
            detail_path, summary_path = write_analysis_csvs(
                output_folder, details, summary
            )
            result = {
                "success": True,
                "details": details,
                "warnings": warnings,
                "detail_path": detail_path,
                "summary_path": summary_path,
                **request,
            }
        except Exception as exc:
            result = {"success": False, "error": exc, **request}
        self._analysis_results.put(result)

    def _finish_analysis(self, result: dict[str, Any]) -> None:
        self._analysis_in_progress = False
        if not result["success"]:
            error = result["error"]
            self.status_var.set(str(error))
            if result["show_dialog"]:
                messagebox.showerror("Không phân tích được", str(error))
            return

        details = result["details"]
        warnings = result["warnings"]
        output_folder = result["folder"] / "analysis_output"
        self._analyzed_capture_files.update(result["capture_files"])
        self._analyzed_regions_signature = result["regions_signature"]
        message = (
            f"Đã phân tích {len(details)} bản ghi cho "
            f"{len(result['regions'])} đoạn.\n\n"
            f"Chi tiết: {result['detail_path']}\n"
            f"Tổng hợp: {result['summary_path']}"
        )
        aligned_images = {
            row["image"]
            for row in details
            if row["alignment_status"] == "auto-aligned"
        }
        reference_capture = result["reference_capture"]
        if aligned_images:
            message += (
                f"\n\nĐã tự căn chỉnh {len(aligned_images)} ảnh về "
                f"{reference_capture.image_path.name if reference_capture else 'ảnh chuẩn'}."
            )
        if warnings:
            message += "\n\nCảnh báo:\n" + "\n".join(warnings[:8])
            if len(warnings) > 8:
                message += f"\n... và {len(warnings) - 8} cảnh báo khác."
        if result["show_dialog"]:
            messagebox.showinfo("Phân tích hoàn tất", message)
        self.status_var.set(
            f"{'Đã xuất kết quả' if result['show_dialog'] else 'Tự động cập nhật kết quả'} "
            f"trong {output_folder}. {len(warnings)} ảnh bị bỏ qua/có cảnh báo."
        )


def main() -> None:
    root = tk.Tk()
    TrafficAnalyzer(root)
    root.mainloop()


if __name__ == "__main__":
    main()
