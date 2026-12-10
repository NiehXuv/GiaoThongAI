from __future__ import annotations

import csv
import json
import math
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image
from pyproj import CRS, Transformer


LOCAL_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
EARTH_RADIUS_M = 6_378_137.0
TRAFFIC_LABELS = {
    1: "Thông thoáng",
    2: "Chậm",
    3: "Ùn tắc",
    4: "Ùn tắc nặng",
}
PERIOD_LABELS = (
    "Cao điểm sáng",
    "Cao điểm trưa",
    "Cao điểm chiều",
    "Giờ thường",
)


@dataclass(frozen=True)
class Junction:
    junction_id: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class RoadEdge:
    edge_id: str
    from_node: str
    to_node: str
    shape: tuple[tuple[float, float], ...]
    length_m: float


@dataclass(frozen=True)
class Network:
    path: Path
    junctions: dict[str, Junction]
    edges: dict[str, RoadEdge]


@dataclass(frozen=True)
class Capture:
    json_path: Path
    image_path: Path
    metadata: dict[str, Any]
    captured_at: datetime


@dataclass(frozen=True)
class ImageAlignment:
    image: Image.Image
    status: str
    max_corner_shift_px: float
    inlier_count: int
    inlier_ratio: float


def _mercator(latitude: float, longitude: float) -> tuple[float, float]:
    latitude = max(-85.05112878, min(85.05112878, latitude))
    latitude_radians = math.radians(latitude)
    return (
        EARTH_RADIUS_M * math.radians(longitude),
        EARTH_RADIUS_M
        * math.log(math.tan(math.pi / 4 + latitude_radians / 2)),
    )


def solve_homography(
    source_points: list[tuple[float, float]],
    target_points: list[tuple[float, float]],
) -> tuple[dict[str, Any], float]:
    if len(source_points) != len(target_points) or len(source_points) < 4:
        raise ValueError("Cần ít nhất bốn cặp điểm tọa độ để căn chỉnh.")

    projected = [_mercator(lat, lon) for lat, lon in source_points]
    center_x = sum(point[0] for point in projected) / len(projected)
    center_y = sum(point[1] for point in projected) / len(projected)
    scale = math.sqrt(
        sum(
            (x - center_x) ** 2 + (y - center_y) ** 2
            for x, y in projected
        )
        / len(projected)
    )
    if not math.isfinite(scale) or scale < 1e-6:
        raise ValueError("Các điểm tọa độ địa lý quá gần nhau.")

    rows: list[list[float]] = []
    values: list[float] = []
    for (x_raw, y_raw), (pixel_x, pixel_y) in zip(
        projected, target_points, strict=True
    ):
        x = (x_raw - center_x) / scale
        y = (y_raw - center_y) / scale
        rows.append([x, y, 1, 0, 0, 0, -pixel_x * x, -pixel_x * y])
        values.append(pixel_x)
        rows.append([0, 0, 0, x, y, 1, -pixel_y * x, -pixel_y * y])
        values.append(pixel_y)

    matrix, _, rank, _ = np.linalg.lstsq(
        np.asarray(rows, dtype=float), np.asarray(values, dtype=float), rcond=None
    )
    if rank < 8:
        raise ValueError("Các điểm căn chỉnh bị trùng hoặc gần thẳng hàng.")

    transform = {
        "matrix": matrix.tolist(),
        "center_x": center_x,
        "center_y": center_y,
        "scale": scale,
    }
    errors = [
        math.dist(project_to_pixel(lat, lon, transform), target)
        for (lat, lon), target in zip(source_points, target_points, strict=True)
    ]
    return transform, max(errors, default=0.0)


def project_to_pixel(
    latitude: float, longitude: float, transform: dict[str, Any]
) -> tuple[float, float]:
    x_raw, y_raw = _mercator(latitude, longitude)
    x = (x_raw - float(transform["center_x"])) / float(transform["scale"])
    y = (y_raw - float(transform["center_y"])) / float(transform["scale"])
    matrix = transform["matrix"]
    denominator = matrix[6] * x + matrix[7] * y + 1
    if abs(denominator) < 1e-12:
        raise ValueError("Điểm nằm ngoài vùng hiệu chuẩn.")
    return (
        (matrix[0] * x + matrix[1] * y + matrix[2]) / denominator,
        (matrix[3] * x + matrix[4] * y + matrix[5]) / denominator,
    )


def load_network(path: Path) -> Network:
    root = ET.parse(path).getroot()
    location = root.find("location")
    if location is None:
        raise ValueError("Tệp SUMO không có thẻ <location> để đổi tọa độ.")

    offsets = [float(value) for value in location.attrib["netOffset"].split(",")]
    source_crs = CRS.from_user_input(location.attrib["projParameter"])
    transformer = Transformer.from_crs(source_crs, CRS.from_epsg(4326), always_xy=True)

    def to_lat_lon(x: float, y: float) -> tuple[float, float]:
        longitude, latitude = transformer.transform(x - offsets[0], y - offsets[1])
        return latitude, longitude

    junctions: dict[str, Junction] = {}
    for element in root.findall("junction"):
        junction_id = element.attrib.get("id", "")
        if not junction_id or element.attrib.get("type") == "internal":
            continue
        latitude, longitude = to_lat_lon(
            float(element.attrib["x"]), float(element.attrib["y"])
        )
        junctions[junction_id] = Junction(junction_id, latitude, longitude)

    edges: dict[str, RoadEdge] = {}
    for element in root.findall("edge"):
        edge_id = element.attrib.get("id", "")
        if not edge_id or element.attrib.get("function") == "internal":
            continue
        lane = element.find("lane")
        if lane is None:
            continue
        shape = tuple(
            to_lat_lon(float(pair.split(",")[0]), float(pair.split(",")[1]))
            for pair in lane.attrib["shape"].split()
        )
        if len(shape) < 2:
            continue
        edges[edge_id] = RoadEdge(
            edge_id=edge_id,
            from_node=element.attrib.get("from", ""),
            to_node=element.attrib.get("to", ""),
            shape=shape,
            length_m=float(lane.attrib.get("length", "0")),
        )
    if not edges:
        raise ValueError("Không tìm thấy đoạn đường hợp lệ trong mạng SUMO.")
    return Network(path=path, junctions=junctions, edges=edges)


def read_capture(json_path: Path) -> Capture:
    metadata = json.loads(json_path.read_text(encoding="utf-8"))
    capture_time = datetime.fromisoformat(
        metadata["capturedAt"].replace("Z", "+00:00")
    )
    if capture_time.tzinfo is None:
        raise ValueError(f"Thời điểm chụp thiếu múi giờ: {json_path.name}")
    image_path = json_path.with_suffix(".png")
    if not image_path.is_file():
        image_field = metadata.get("image", "")
        candidate = json_path.parent / Path(image_field).name
        if candidate.is_file():
            image_path = candidate
        else:
            raise FileNotFoundError(f"Không tìm thấy ảnh PNG đi kèm {json_path.name}.")
    return Capture(
        json_path=json_path,
        image_path=image_path,
        metadata=metadata,
        captured_at=capture_time.astimezone(LOCAL_TIMEZONE),
    )


def map_views_match(source_view: Any, reference_view: Any) -> bool:
    if not isinstance(source_view, list) or not isinstance(reference_view, list):
        return False
    if len(source_view) != len(reference_view):
        return False
    for index, (source_value, reference_value) in enumerate(
        zip(source_view, reference_view, strict=True)
    ):
        if isinstance(source_value, str) or isinstance(reference_value, str):
            if source_value != reference_value:
                return False
        else:
            try:
                tolerance = 0.001 if index == 2 else 1e-6
                if abs(float(source_value) - float(reference_value)) > tolerance:
                    return False
            except (TypeError, ValueError):
                return False
    return True


def capture_view_matches_reference(
    image_metadata: dict[str, Any], reference_metadata: dict[str, Any]
) -> bool:
    reference_view = reference_metadata.get("mapView")
    if reference_view is None:
        return True
    return map_views_match(image_metadata.get("mapView"), reference_view)


def _capture_frames_differ(
    source_metadata: dict[str, Any], reference_metadata: dict[str, Any]
) -> bool:
    source_view = source_metadata.get("mapView")
    reference_view = reference_metadata.get("mapView")
    if source_view is not None or reference_view is not None:
        if not map_views_match(source_view, reference_view):
            return True

    source_bounds = source_metadata.get("cropBoundsInSourcePixels")
    reference_bounds = reference_metadata.get("cropBoundsInSourcePixels")
    if not isinstance(source_bounds, dict) or not isinstance(reference_bounds, dict):
        return True

    bound_fields = ("left", "top", "width", "height")
    if any(
        field not in source_bounds or field not in reference_bounds
        for field in bound_fields
    ):
        return True
    try:
        bounds_differ = any(
            abs(float(source_bounds[field]) - float(reference_bounds[field])) > 2
            for field in bound_fields
            if field in source_bounds and field in reference_bounds
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Thông tin khung cắt ảnh không hợp lệ.") from exc
    if bounds_differ:
        return True

    source_error = source_metadata.get("calibrationMaxFitErrorPixels")
    reference_error = reference_metadata.get("calibrationMaxFitErrorPixels")
    if source_error is None or reference_error is None:
        return False
    try:
        return abs(float(source_error) - float(reference_error)) > 2
    except (TypeError, ValueError) as exc:
        raise ValueError("Sai số hiệu chuẩn ảnh không hợp lệ.") from exc


def align_image_to_reference(
    image: Image.Image,
    image_metadata: dict[str, Any],
    reference_image: Image.Image,
    reference_metadata: dict[str, Any],
) -> ImageAlignment:
    source = image.convert("RGBA")
    reference = reference_image.convert("RGBA")
    if source.size != reference.size:
        raise ValueError(
            f"Kích thước ảnh {source.width}x{source.height} không khớp ảnh chuẩn "
            f"{reference.width}x{reference.height}."
        )
    image_name = image_metadata.get("image")
    reference_name = reference_metadata.get("image")
    if image_name and image_name == reference_name:
        return ImageAlignment(source, "reference", 0.0, 0, 1.0)
    if not _capture_frames_differ(image_metadata, reference_metadata):
        return ImageAlignment(source, "unchanged", 0.0, 0, 1.0)

    source_pixels = np.asarray(source)
    reference_pixels = np.asarray(reference)
    source_gray = cv2.cvtColor(source_pixels, cv2.COLOR_RGBA2GRAY)
    reference_gray = cv2.cvtColor(reference_pixels, cv2.COLOR_RGBA2GRAY)
    source_mask = np.where(source_pixels[:, :, 3] > 220, 255, 0).astype(np.uint8)
    reference_mask = np.where(
        reference_pixels[:, :, 3] > 220, 255, 0
    ).astype(np.uint8)
    detector = cv2.ORB_create(
        nfeatures=3000,
        scaleFactor=1.2,
        nlevels=8,
        edgeThreshold=15,
        fastThreshold=12,
    )
    source_keypoints, source_descriptors = detector.detectAndCompute(
        source_gray, source_mask
    )
    reference_keypoints, reference_descriptors = detector.detectAndCompute(
        reference_gray, reference_mask
    )
    if source_descriptors is None or reference_descriptors is None:
        raise ValueError("Không đủ đặc trưng ảnh để tự căn chỉnh.")

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(source_descriptors, reference_descriptors, k=2)
    matches = [
        first
        for pair in pairs
        if len(pair) == 2
        for first, second in [pair]
        if first.distance < 0.75 * second.distance
    ]
    if len(matches) < 20:
        raise ValueError(
            f"Chỉ tìm được {len(matches)} điểm khớp; không đủ tin cậy để căn chỉnh."
        )

    source_points = np.float32(
        [source_keypoints[match.queryIdx].pt for match in matches]
    ).reshape(-1, 1, 2)
    reference_points = np.float32(
        [reference_keypoints[match.trainIdx].pt for match in matches]
    ).reshape(-1, 1, 2)
    transform, inliers = cv2.findHomography(
        source_points,
        reference_points,
        cv2.RANSAC,
        4.0,
        maxIters=5000,
        confidence=0.995,
    )
    if transform is None or inliers is None or not np.isfinite(transform).all():
        raise ValueError("Không tìm được phép biến đổi ảnh đáng tin cậy.")

    inlier_mask = inliers.ravel().astype(bool)
    inlier_count = int(np.count_nonzero(inlier_mask))
    inlier_ratio = inlier_count / len(matches)
    if inlier_count < 20 or inlier_ratio < 0.5:
        raise ValueError(
            f"Độ tin cậy khớp ảnh thấp ({inlier_count}/{len(matches)} điểm)."
        )

    matched_source_points = source_points.reshape(-1, 2)[inlier_mask]
    spread = np.ptp(matched_source_points, axis=0)
    width, height = source.size
    if spread[0] < width * 0.35 or spread[1] < height * 0.35:
        raise ValueError("Các điểm khớp không bao phủ đủ rộng vùng bản đồ.")

    projected_matches = cv2.perspectiveTransform(source_points, transform).reshape(
        -1, 2
    )
    reprojection_errors = np.linalg.norm(
        projected_matches[inlier_mask] - reference_points.reshape(-1, 2)[inlier_mask],
        axis=1,
    )
    if float(np.percentile(reprojection_errors, 95)) > 6:
        raise ValueError("Sai số khớp ảnh quá lớn; đã bỏ qua ảnh để tránh phân tích nhầm.")

    corners = np.float32(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
    ).reshape(-1, 1, 2)
    projected_corners = cv2.perspectiveTransform(corners, transform).reshape(-1, 2)
    if not np.isfinite(projected_corners).all():
        raise ValueError("Phép căn chỉnh tạo tọa độ ảnh không hợp lệ.")
    corner_shifts = projected_corners - corners.reshape(-1, 2)
    max_corner_shift = float(np.max(np.linalg.norm(corner_shifts, axis=1)))
    if max_corner_shift > 120:
        raise ValueError(
            f"Ảnh lệch quá xa ({max_corner_shift:.1f}px); đã bỏ qua để tránh "
            "gán sai đoạn đường."
        )

    source_corners = corners.reshape(-1, 2)
    edge_scales = [
        np.linalg.norm(
            projected_corners[(index + 1) % 4] - projected_corners[index]
        )
        / np.linalg.norm(
            source_corners[(index + 1) % 4] - source_corners[index]
        )
        for index in range(4)
    ]
    if min(edge_scales) < 0.85 or max(edge_scales) > 1.15:
        raise ValueError("Tỷ lệ biến dạng vượt giới hạn tự căn chỉnh.")

    if max_corner_shift <= 2:
        return ImageAlignment(
            source, "unchanged", max_corner_shift, inlier_count, inlier_ratio
        )

    aligned_pixels = cv2.warpPerspective(
        source_pixels,
        transform,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )
    return ImageAlignment(
        Image.fromarray(aligned_pixels),
        "auto-aligned",
        max_corner_shift,
        inlier_count,
        inlier_ratio,
    )


def transform_from_capture(capture: Capture) -> tuple[dict[str, Any], float]:
    geo_points = capture.metadata.get("polygon")
    pixel_points = capture.metadata.get("polygonCropPixels")
    if not geo_points or not pixel_points:
        raise ValueError(f"JSON thiếu polygon hoặc polygonCropPixels: {capture.json_path}")
    source = [(float(point[0]), float(point[1])) for point in geo_points]
    target = [(float(point[0]), float(point[1])) for point in pixel_points]
    transform, fit_error = solve_homography(source, target)
    original_fit_error = float(
        capture.metadata.get("calibrationMaxFitErrorPixels", 0.0)
    )
    return transform, max(fit_error, original_fit_error)


def peak_period(moment: datetime) -> str:
    value = moment.hour * 60 + moment.minute
    if 7 * 60 <= value < 9 * 60:
        return "Cao điểm sáng"
    if 11 * 60 + 30 <= value < 13 * 60 + 30:
        return "Cao điểm trưa"
    if 17 * 60 <= value < 19 * 60:
        return "Cao điểm chiều"
    return "Giờ thường"


def _traffic_class(rgb: np.ndarray) -> int:
    red, green, blue = (int(value) for value in rgb)
    maximum = max(red, green, blue)
    minimum = min(red, green, blue)
    if maximum < 75 or maximum == 0:
        return 0
    saturation = (maximum - minimum) / maximum
    if saturation < 0.32:
        return 0
    hue = 0.0
    if maximum == red:
        hue = ((green - blue) / (maximum - minimum)) % 6
    elif maximum == green:
        hue = (blue - red) / (maximum - minimum) + 2
    else:
        hue = (red - green) / (maximum - minimum) + 4
    hue /= 6
    if hue < 0.035 or hue >= 0.96:
        return 4
    if hue < 0.105:
        return 3
    if hue < 0.19:
        return 2
    if 0.28 <= hue <= 0.53:
        return 1
    return 0


def _sample_segment(
    pixels: np.ndarray,
    edge_shapes: list[list[tuple[float, float]]],
    radius: int = 3,
) -> tuple[float | None, float, int]:
    height, width = pixels.shape[:2]
    levels: list[int] = []
    sample_count = 0
    for shape in edge_shapes:
        for start, end in zip(shape, shape[1:]):
            length = math.dist(start, end)
            steps = max(1, math.ceil(length / 2.5))
            for step in range(steps + 1):
                ratio = step / steps
                x = round(start[0] + (end[0] - start[0]) * ratio)
                y = round(start[1] + (end[1] - start[1]) * ratio)
                if not (0 <= x < width and 0 <= y < height):
                    continue
                sample_count += 1
                x0, x1 = max(0, x - radius), min(width, x + radius + 1)
                y0, y1 = max(0, y - radius), min(height, y + radius + 1)
                patch = pixels[y0:y1, x0:x1]
                candidates = patch[patch[:, :, 3] > 220, :3]
                if candidates.size == 0:
                    continue
                classes = [_traffic_class(color) for color in candidates]
                classes = [traffic_class for traffic_class in classes if traffic_class]
                if not classes:
                    continue
                counts = Counter(classes)
                level, votes = counts.most_common(1)[0]
                if votes >= 2 or len(candidates) <= 2:
                    levels.append(level)
    if not levels:
        return None, 0.0, sample_count
    coverage = len(levels) / max(sample_count, 1)
    return float(np.mean(levels)), coverage, sample_count


def _score_label(score: float | None) -> str:
    if score is None:
        return "Không đủ dữ liệu"
    if score < 1.5:
        return TRAFFIC_LABELS[1]
    if score < 2.5:
        return TRAFFIC_LABELS[2]
    if score < 3.5:
        return TRAFFIC_LABELS[3]
    return TRAFFIC_LABELS[4]


def validate_region(points: list[list[float]] | list[tuple[float, float]]) -> None:
    if len(points) != 4:
        raise ValueError("Mỗi đoạn cần đúng bốn tọa độ góc.")
    if any(
        len(point) != 2 or not all(math.isfinite(float(value)) for value in point)
        for point in points
    ):
        raise ValueError("Tọa độ vùng đoạn đường không hợp lệ.")

    def orientation(
        first: tuple[float, float],
        second: tuple[float, float],
        third: tuple[float, float],
    ) -> float:
        return (second[0] - first[0]) * (third[1] - first[1]) - (
            second[1] - first[1]
        ) * (third[0] - first[0])

    normalized = [(float(point[0]), float(point[1])) for point in points]
    if len(set(normalized)) != 4:
        raise ValueError("Bốn tọa độ góc phải khác nhau.")
    area = abs(
        sum(
            normalized[index][0] * normalized[(index + 1) % 4][1]
            - normalized[(index + 1) % 4][0] * normalized[index][1]
            for index in range(4)
        )
    ) / 2
    if area < 4:
        raise ValueError("Bốn điểm quá gần nhau để tạo thành vùng phân tích.")

    first_pair = (
        orientation(normalized[0], normalized[1], normalized[2])
        * orientation(normalized[0], normalized[1], normalized[3])
        < 0
        and orientation(normalized[2], normalized[3], normalized[0])
        * orientation(normalized[2], normalized[3], normalized[1])
        < 0
    )
    second_pair = (
        orientation(normalized[1], normalized[2], normalized[3])
        * orientation(normalized[1], normalized[2], normalized[0])
        < 0
        and orientation(normalized[3], normalized[0], normalized[1])
        * orientation(normalized[3], normalized[0], normalized[2])
        < 0
    )
    if first_pair or second_pair:
        raise ValueError("Các điểm tạo thành hình tự cắt. Hãy nhấp bốn góc theo thứ tự quanh đoạn.")


def _sample_region(
    pixels: np.ndarray, points: list[list[float]] | list[tuple[float, float]]
) -> tuple[float | None, float, int, dict[int, float]]:
    validate_region(points)
    height, width = pixels.shape[:2]
    polygon = np.asarray(points, dtype=float)
    x0 = max(0, int(math.floor(float(np.min(polygon[:, 0])))))
    x1 = min(width, int(math.ceil(float(np.max(polygon[:, 0]))) + 1))
    y0 = max(0, int(math.floor(float(np.min(polygon[:, 1])))))
    y1 = min(height, int(math.ceil(float(np.max(polygon[:, 1]))) + 1))
    if x0 >= x1 or y0 >= y1:
        return None, 0.0, 0, {}

    grid_y, grid_x = np.mgrid[y0:y1, x0:x1]
    inside = np.zeros(grid_x.shape, dtype=bool)
    previous = polygon[-1]
    for current in polygon:
        crosses = (current[1] > grid_y) != (previous[1] > grid_y)
        denominator = previous[1] - current[1]
        intersection_x = (
            (previous[0] - current[0]) * (grid_y - current[1])
            / (denominator if denominator != 0 else 1)
            + current[0]
        )
        inside ^= crosses & (grid_x < intersection_x)
        previous = current

    roi_pixels = pixels[y0:y1, x0:x1]
    eligible = inside & (roi_pixels[:, :, 3] > 220)
    total_pixels = int(np.count_nonzero(inside))
    if total_pixels == 0:
        return None, 0.0, 0, {}

    colors = roi_pixels[eligible, :3].astype(np.int16)
    if colors.size == 0:
        return None, 0.0, total_pixels, {}
    red, green, blue = colors.T
    maximum = np.maximum(np.maximum(red, green), blue)
    minimum = np.minimum(np.minimum(red, green), blue)
    delta = maximum - minimum
    saturation = np.divide(
        delta,
        maximum,
        out=np.zeros_like(delta, dtype=float),
        where=maximum > 0,
    )
    valid = (maximum >= 75) & (saturation >= 0.32) & (delta > 0)
    hue = np.zeros(len(colors), dtype=float)
    red_max = valid & (maximum == red)
    green_max = valid & (maximum == green) & ~red_max
    blue_max = valid & (maximum == blue) & ~red_max & ~green_max
    hue[red_max] = ((green[red_max] - blue[red_max]) / delta[red_max]) % 6
    hue[green_max] = (
        (blue[green_max] - red[green_max]) / delta[green_max] + 2
    )
    hue[blue_max] = (
        (red[blue_max] - green[blue_max]) / delta[blue_max] + 4
    )
    hue /= 6

    classes = np.zeros(len(colors), dtype=np.uint8)
    classes[valid & ((hue < 0.035) | (hue >= 0.96))] = 4
    classes[valid & (hue >= 0.035) & (hue < 0.105)] = 3
    classes[valid & (hue >= 0.105) & (hue < 0.19)] = 2
    classes[valid & (hue >= 0.28) & (hue <= 0.53)] = 1
    classified = classes[classes > 0]
    if classified.size == 0:
        return None, 0.0, total_pixels, {}
    counts = Counter(int(value) for value in classified)
    classified_count = int(classified.size)
    distribution = {
        level: round(counts.get(level, 0) * 100 / classified_count, 2)
        for level in TRAFFIC_LABELS
    }
    return (
        float(np.mean(classified)),
        classified_count / total_pixels,
        total_pixels,
        distribution,
    )


def analyze_regions(
    folder: Path,
    regions: dict[str, list[list[float]]],
    reference_image_size: tuple[int, int] | None = None,
    reference_capture: Capture | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    captures: list[Capture] = []
    warnings: list[str] = []
    for path in sorted(folder.glob("*.json")):
        try:
            captures.append(read_capture(path))
        except (KeyError, ValueError, OSError, FileNotFoundError) as exc:
            warnings.append(f"Bỏ qua {path.name}: {exc}")
    if not captures:
        raise FileNotFoundError(f"Không có JSON metadata hợp lệ trong {folder}.")
    if not regions:
        raise ValueError("Hãy tạo ít nhất một đoạn có đủ bốn tọa độ.")
    for name, points in regions.items():
        if not name.strip():
            raise ValueError("Tên đoạn đường không được để trống.")
        validate_region(points)

    reference_image = None
    if reference_capture is not None:
        with Image.open(reference_capture.image_path) as source:
            reference_image = source.convert("RGBA")
    reference_frame_version = (
        reference_capture.metadata.get("coordinateFrameVersion")
        if reference_capture is not None
        else None
    )

    detail_rows: list[dict[str, Any]] = []
    for capture in captures:
        with Image.open(capture.image_path) as source:
            image = source.convert("RGBA")
        if reference_image_size and image.size != reference_image_size:
            warnings.append(
                f"Bỏ qua {capture.image_path.name}: kích thước {image.width}x{image.height} "
                f"khác ảnh dùng để đánh dấu {reference_image_size[0]}x{reference_image_size[1]}."
            )
            continue
        if (
            reference_frame_version is not None
            and capture.metadata.get("coordinateFrameVersion")
            != reference_frame_version
        ):
            warnings.append(
                f"Bỏ qua {capture.image_path.name}: định dạng khung ảnh "
                f"khác ảnh chuẩn {reference_capture.image_path.name}."
            )
            continue
        if (
            reference_capture is not None
            and not capture_view_matches_reference(
                capture.metadata, reference_capture.metadata
            )
        ):
            warnings.append(
                f"Bỏ qua {capture.image_path.name}: camera Maps khác ảnh chuẩn "
                f"{reference_capture.image_path.name}."
            )
            continue
        alignment = ImageAlignment(image, "not-checked", 0.0, 0, 1.0)
        if reference_capture is not None and reference_image is not None:
            try:
                alignment = align_image_to_reference(
                    image,
                    capture.metadata,
                    reference_image,
                    reference_capture.metadata,
                )
            except ValueError as exc:
                warnings.append(
                    f"Bỏ qua {capture.image_path.name}: không thể khớp với ảnh "
                    f"chuẩn {reference_capture.image_path.name}: {exc}"
                )
                continue
            if alignment.status == "auto-aligned":
                warnings.append(
                    f"Tự căn chỉnh {capture.image_path.name} với ảnh chuẩn "
                    f"{reference_capture.image_path.name} "
                    f"(lệch tối đa {alignment.max_corner_shift_px:.1f}px; "
                    f"{alignment.inlier_count} điểm khớp)."
                )
        pixels = np.asarray(alignment.image)
        for segment_name, points in regions.items():
            score, coverage, sample_count, distribution = _sample_region(
                pixels, points
            )
            detail_rows.append(
                {
                    "captured_at_local": capture.captured_at.isoformat(),
                    "date": capture.captured_at.date().isoformat(),
                    "time": capture.captured_at.strftime("%H:%M:%S"),
                    "period": peak_period(capture.captured_at),
                    "segment": segment_name,
                    "mean_congestion_score": (
                        round(score, 3) if score is not None else ""
                    ),
                    "traffic_level": _score_label(score),
                    "color_coverage_percent": round(coverage * 100, 1),
                    "green_percent": distribution.get(1, 0.0),
                    "yellow_percent": distribution.get(2, 0.0),
                    "orange_percent": distribution.get(3, 0.0),
                    "red_percent": distribution.get(4, 0.0),
                    "sample_pixels": sample_count,
                    "image": capture.image_path.name,
                    "alignment_status": alignment.status,
                    "alignment_shift_px": round(alignment.max_corner_shift_px, 2),
                    "alignment_inlier_ratio": (
                        round(alignment.inlier_ratio, 3)
                        if alignment.inlier_count
                        else ""
                    ),
                    "alignment_reference": (
                        reference_capture.image_path.name
                        if reference_capture is not None
                        else ""
                    ),
                }
            )
    if not detail_rows:
        raise ValueError("Không có ảnh nào cùng kích thước với ảnh dùng để đánh dấu.")

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in detail_rows:
        grouped[(row["segment"], row["period"])].append(row)
    summary_rows: list[dict[str, Any]] = []
    for segment_name in sorted(regions):
        for period in PERIOD_LABELS:
            rows = grouped[(segment_name, period)]
            usable = [
                row for row in rows if row["mean_congestion_score"] != ""
            ]
            average = (
                float(np.mean([row["mean_congestion_score"] for row in usable]))
                if usable
                else None
            )
            summary: dict[str, Any] = {
                "segment": segment_name,
                "period": period,
                "average_congestion_score": (
                    round(average, 3) if average is not None else ""
                ),
                "average_traffic_level": (
                    _score_label(average)
                    if average is not None
                    else "Không đủ dữ liệu"
                    if rows
                    else "Chưa có ảnh"
                ),
                "average_color_coverage_percent": (
                    round(
                        float(
                            np.mean(
                                [row["color_coverage_percent"] for row in rows]
                            )
                        ),
                        1,
                    )
                    if rows
                    else 0.0
                ),
                "capture_count": len(rows),
                "usable_capture_count": len(usable),
            }
            for key in (
                "green_percent",
                "yellow_percent",
                "orange_percent",
                "red_percent",
            ):
                summary[f"average_{key}"] = (
                    round(float(np.mean([row[key] for row in usable])), 2)
                    if usable
                    else 0.0
                )
            summary_rows.append(summary)
    return detail_rows, summary_rows, sorted(set(warnings))


def analyze_folder(
    network: Network,
    folder: Path,
    segments: dict[str, list[str]],
    manual_transform: dict[str, Any] | None = None,
    manual_image_size: tuple[int, int] | None = None,
    manual_reference_pixels: list[list[float]] | None = None,
    manual_fit_error_pixels: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    captures = []
    warnings: list[str] = []
    for path in sorted(folder.glob("*.json")):
        try:
            captures.append(read_capture(path))
        except (KeyError, ValueError, OSError, FileNotFoundError) as exc:
            warnings.append(f"Bỏ qua {path.name}: {exc}")
    if not captures:
        raise FileNotFoundError(f"Không có JSON metadata trong {folder}.")

    detail_rows: list[dict[str, Any]] = []
    for capture in captures:
        image = Image.open(capture.image_path).convert("RGBA")
        pixels = np.asarray(image)
        metadata_transform, fit_error = transform_from_capture(capture)
        transform = metadata_transform
        same_reference_view = False
        capture_reference_pixels = capture.metadata.get("polygonCropPixels")
        if (
            manual_reference_pixels is not None
            and capture_reference_pixels is not None
            and len(manual_reference_pixels) == len(capture_reference_pixels)
        ):
            same_reference_view = all(
                math.dist(expected, actual) <= 3
                for expected, actual in zip(
                    manual_reference_pixels, capture_reference_pixels, strict=True
                )
            )
        if (
            manual_transform is not None
            and manual_image_size == image.size
            and same_reference_view
        ):
            transform = manual_transform
            fit_error = manual_fit_error_pixels or 0.0
        elif manual_transform is not None:
            warnings.append(
                f"{capture.image_path.name}: kích thước hoặc khung bản đồ khác ảnh "
                "đã căn chỉnh; dùng phép căn chỉnh trong JSON."
            )
        if fit_error > 20:
            warnings.append(
                f"{capture.image_path.name}: sai số khớp JSON {fit_error:.1f}px; "
                "kết quả định vị có thể lệch."
            )

        edge_pixel_shapes: dict[str, list[tuple[float, float]]] = {}
        for edge_id, edge in network.edges.items():
            try:
                edge_pixel_shapes[edge_id] = [
                    project_to_pixel(lat, lon, transform)
                    for lat, lon in edge.shape
                ]
            except ValueError:
                continue

        for segment_name, edge_ids in segments.items():
            shapes = [
                edge_pixel_shapes[edge_id]
                for edge_id in edge_ids
                if edge_id in edge_pixel_shapes
            ]
            score, coverage, sample_count = _sample_segment(pixels, shapes)
            detail_rows.append(
                {
                    "captured_at_local": capture.captured_at.isoformat(),
                    "date": capture.captured_at.date().isoformat(),
                    "time": capture.captured_at.strftime("%H:%M:%S"),
                    "period": peak_period(capture.captured_at),
                    "segment": segment_name,
                    "mean_congestion_score": (
                        round(score, 3) if score is not None else ""
                    ),
                    "traffic_level": _score_label(score),
                    "color_coverage_percent": round(coverage * 100, 1),
                    "sample_points": sample_count,
                    "image": capture.image_path.name,
                    "georeference_fit_error_px": round(fit_error, 2),
                }
            )

    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    capture_counts: Counter[tuple[str, str]] = Counter()
    for row in detail_rows:
        key = (row["segment"], row["period"])
        capture_counts[key] += 1
        if row["mean_congestion_score"] != "":
            grouped[key].append(
                float(row["mean_congestion_score"])
            )
    summary_rows = []
    for segment in sorted(segments):
        for period in PERIOD_LABELS:
            scores = grouped[(segment, period)]
            capture_count = capture_counts[(segment, period)]
            average = float(np.mean(scores)) if scores else None
            summary_rows.append(
                {
                    "segment": segment,
                    "period": period,
                    "average_congestion_score": (
                        round(average, 3) if average is not None else ""
                    ),
                    "average_traffic_level": (
                        _score_label(average)
                        if average is not None
                        else "Không đủ dữ liệu"
                        if capture_count
                        else "Chưa có ảnh"
                    ),
                    "capture_count": capture_count,
                    "usable_capture_count": len(scores),
                }
            )
    return detail_rows, summary_rows, sorted(set(warnings))


def write_analysis_csvs(
    output_folder: Path,
    detail_rows: list[dict[str, Any]],
    summary_rows: list[dict[str, Any]],
) -> tuple[Path, Path]:
    output_folder.mkdir(parents=True, exist_ok=True)
    details_path = output_folder / "traffic_by_capture.csv"
    summary_path = output_folder / "traffic_by_period.csv"
    for path, rows in ((details_path, detail_rows), (summary_path, summary_rows)):
        if not rows:
            raise ValueError("Không có kết quả để ghi CSV.")
        with path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return details_path, summary_path
