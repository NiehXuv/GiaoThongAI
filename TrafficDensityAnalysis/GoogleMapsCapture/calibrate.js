const EARTH_RADIUS_M = 6378137;
const image = document.getElementById("map-image");
const statusElement = document.getElementById("status");
const saveButton = document.getElementById("save");
let pending;
let anchors = [];

function showStatus(text, isError = false) {
  statusElement.textContent = text;
  statusElement.style.color = isError ? "#b42318" : "#334155";
}

function projectMercator(latitude, longitude) {
  const lat = Math.max(-85.05112878, Math.min(85.05112878, latitude));
  const radians = (lat * Math.PI) / 180;
  return [
    EARTH_RADIUS_M * ((longitude * Math.PI) / 180),
    EARTH_RADIUS_M * Math.log(Math.tan(Math.PI / 4 + radians / 2))
  ];
}

function solveLinearSystem(matrix, values) {
  const size = values.length;
  const augmented = matrix.map((row, i) => [...row, values[i]]);
  for (let column = 0; column < size; column += 1) {
    let pivot = column;
    for (let row = column + 1; row < size; row += 1) {
      if (Math.abs(augmented[row][column]) > Math.abs(augmented[pivot][column])) {
        pivot = row;
      }
    }
    if (Math.abs(augmented[pivot][column]) < 1e-10) {
      throw new Error("Các điểm hiệu chuẩn bị trùng hoặc gần thẳng hàng.");
    }
    [augmented[column], augmented[pivot]] = [augmented[pivot], augmented[column]];
    const divisor = augmented[column][column];
    for (let j = column; j <= size; j += 1) augmented[column][j] /= divisor;
    for (let row = 0; row < size; row += 1) {
      if (row === column) continue;
      const factor = augmented[row][column];
      for (let j = column; j <= size; j += 1) {
        augmented[row][j] -= factor * augmented[column][j];
      }
    }
  }
  return augmented.map((row) => row[size]);
}

function maximumNormalizedTriangleArea(points, xKey, yKey) {
  const centerX = points.reduce((sum, point) => sum + point[xKey], 0) / points.length;
  const centerY = points.reduce((sum, point) => sum + point[yKey], 0) / points.length;
  const scale = Math.sqrt(
    points.reduce(
      (sum, point) =>
        sum +
        (point[xKey] - centerX) ** 2 +
        (point[yKey] - centerY) ** 2,
      0
    ) / points.length
  );
  if (!Number.isFinite(scale) || scale < 1e-9) return 0;
  const normalized = points.map((point) => [
    (point[xKey] - centerX) / scale,
    (point[yKey] - centerY) / scale
  ]);
  let maxArea = 0;
  for (let i = 0; i < normalized.length; i += 1) {
    for (let j = i + 1; j < normalized.length; j += 1) {
      for (let k = j + 1; k < normalized.length; k += 1) {
        const [ax, ay] = normalized[i];
        const [bx, by] = normalized[j];
        const [cx, cy] = normalized[k];
        maxArea = Math.max(
          maxArea,
          Math.abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))
        );
      }
    }
  }
  return maxArea;
}

function solveHomography(points) {
  if (points.length < 4) {
    throw new Error("Cần ít nhất bốn điểm hiệu chuẩn.");
  }
  const projected = points.map((point) => {
    const [x, y] = projectMercator(point.lat, point.lon);
    return { x, y, px: point.px, py: point.py };
  });
  if (
    maximumNormalizedTriangleArea(projected, "x", "y") < 1e-4 ||
    maximumNormalizedTriangleArea(projected, "px", "py") < 1e-4
  ) {
    throw new Error(
      "Các điểm hiệu chuẩn gần thẳng hàng. Hãy chọn điểm trải rộng quanh vùng bản đồ."
    );
  }
  const centerX = projected.reduce((sum, p) => sum + p.x, 0) / projected.length;
  const centerY = projected.reduce((sum, p) => sum + p.y, 0) / projected.length;
  const scale = Math.sqrt(
    projected.reduce(
      (sum, p) => sum + (p.x - centerX) ** 2 + (p.y - centerY) ** 2,
      0
    ) / projected.length
  );
  if (!Number.isFinite(scale) || scale < 1e-6) {
    throw new Error("Điểm hiệu chuẩn cần bao phủ một vùng bản đồ rộng hơn.");
  }

  const rows = [];
  const values = [];
  for (const point of projected) {
    const x = (point.x - centerX) / scale;
    const y = (point.y - centerY) / scale;
    rows.push([x, y, 1, 0, 0, 0, -point.px * x, -point.px * y]);
    values.push(point.px);
    rows.push([0, 0, 0, x, y, 1, -point.py * x, -point.py * y]);
    values.push(point.py);
  }

  const normal = Array.from({ length: 8 }, () => Array(8).fill(0));
  const right = Array(8).fill(0);
  rows.forEach((row, index) => {
    for (let i = 0; i < 8; i += 1) {
      right[i] += row[i] * values[index];
      for (let j = 0; j < 8; j += 1) normal[i][j] += row[i] * row[j];
    }
  });
  const matrix = solveLinearSystem(normal, right);
  const errors = projected.map((point) => {
    const x = (point.x - centerX) / scale;
    const y = (point.y - centerY) / scale;
    const denominator = matrix[6] * x + matrix[7] * y + 1;
    const px = (matrix[0] * x + matrix[1] * y + matrix[2]) / denominator;
    const py = (matrix[3] * x + matrix[4] * y + matrix[5]) / denominator;
    return Math.hypot(px - point.px, py - point.py);
  });
  return {
    transform: { matrix, centerX, centerY, scale },
    maxFitErrorPixels: Math.max(...errors)
  };
}

function renderMarkers() {
  const old = document.querySelectorAll(".marker");
  old.forEach((marker) => marker.remove());
  anchors.forEach((point, index) => {
    const marker = document.createElement("span");
    marker.className = "marker";
    marker.textContent = String(index + 1);
    marker.style.cssText =
      "position:absolute;z-index:2;display:grid;place-items:center;width:25px;height:25px;border:2px solid white;border-radius:50%;background:#ff3020;color:white;font:bold 14px sans-serif;pointer-events:none;transform:translate(-50%,-50%);";
    marker.style.left = `${image.offsetLeft + (point.px / pending.width) * image.clientWidth}px`;
    marker.style.top = `${image.offsetTop + (point.py / pending.height) * image.clientHeight}px`;
    document.getElementById("image-wrap").append(marker);
  });
}

image.addEventListener("click", (event) => {
  if (!pending || anchors.length >= pending.polygon.length) return;
  const bounds = image.getBoundingClientRect();
  const px = ((event.clientX - bounds.left) / bounds.width) * pending.width;
  const py = ((event.clientY - bounds.top) / bounds.height) * pending.height;
  const [lat, lon] = pending.polygon[anchors.length];
  anchors.push({ lat, lon, px, py });
  renderMarkers();
  if (anchors.length === pending.polygon.length) {
    try {
      const { maxFitErrorPixels } = solveHomography(anchors);
      showStatus(
        `Đã chọn ${anchors.length} điểm. Sai số khớp tối đa ${maxFitErrorPixels.toFixed(1)} px.`
      );
      saveButton.disabled = false;
    } catch (error) {
      anchors.pop();
      renderMarkers();
      showStatus(error.message, true);
    }
    return;
  }
  showStatus(`Đã chọn điểm ${anchors.length}/${pending.polygon.length}.`);
});

document.getElementById("reset").addEventListener("click", () => {
  anchors = [];
  saveButton.disabled = true;
  renderMarkers();
  showStatus(`Nhấp vào vị trí của điểm 1/${pending.polygon.length}.`);
});

saveButton.addEventListener("click", async () => {
  try {
    const solved = solveHomography(anchors);
    const response = await chrome.runtime.sendMessage({
      type: "SAVE_CALIBRATION",
      calibration: {
        polygon: pending.polygon,
        mapView: pending.mapView,
        mapUrl: pending.mapUrl,
        width: pending.width,
        height: pending.height,
        anchors,
        ...solved
      }
    });
    if (!response?.ok) {
      throw new Error(response?.error || "Không lưu được dữ liệu hiệu chuẩn.");
    }
    showStatus("Đã lưu hiệu chuẩn. Có thể quay lại tab Maps và bắt đầu chụp.");
    saveButton.disabled = true;
  } catch (error) {
    showStatus(error.message, true);
  }
});

async function initialize() {
  const result = await chrome.runtime.sendMessage({
    type: "GET_PENDING_CALIBRATION"
  });
  if (!result?.pendingCalibration) {
    throw new Error(result?.error || "Không tìm thấy ảnh bản đồ.");
  }
  const { pendingCalibration } = result;
  if (!pendingCalibration?.image || !pendingCalibration?.polygon) {
    showStatus("Không tìm thấy ảnh bản đồ. Hãy mở lại tiện ích trên tab Maps.", true);
    return;
  }
  pending = pendingCalibration;
  const imageLoaded = new Promise((resolve, reject) => {
    image.onload = resolve;
    image.onerror = () => reject(new Error("Không thể tải ảnh bản đồ."));
  });
  image.src = pending.image;
  await imageLoaded;
  pending.width = image.naturalWidth;
  pending.height = image.naturalHeight;
  showStatus(
    `Nhấp lần lượt vào ${pending.polygon.length} đỉnh đa giác. Các tọa độ phải thấy rõ trên ảnh.`
  );
}

initialize().catch((error) => showStatus(error.message, true));
