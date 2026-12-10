const EARTH_RADIUS_M = 6378137;
const video = document.getElementById("source");
let captureStream = null;
let currentTabId = null;

function projectMercator(latitude, longitude) {
  const clampedLatitude = Math.max(-85.05112878, Math.min(85.05112878, latitude));
  const radians = (clampedLatitude * Math.PI) / 180;
  return [
    EARTH_RADIUS_M * ((longitude * Math.PI) / 180),
    EARTH_RADIUS_M * Math.log(Math.tan(Math.PI / 4 + radians / 2))
  ];
}

function mapToPixel(mx, my, transform, width, height, calibration) {
  const x = (mx - transform.centerX) / transform.scale;
  const y = (my - transform.centerY) / transform.scale;
  const matrix = transform.matrix;
  const denominator = matrix[6] * x + matrix[7] * y + 1;
  if (Math.abs(denominator) < 1e-12) {
    throw new Error("Một phần đa giác nằm ngoài vùng hiệu chuẩn.");
  }
  const sourceX =
    (matrix[0] * x + matrix[1] * y + matrix[2]) / denominator;
  const sourceY =
    (matrix[3] * x + matrix[4] * y + matrix[5]) / denominator;
  return [
    (sourceX * width) / calibration.width,
    (sourceY * height) / calibration.height
  ];
}

function solveLinearSystem(matrix, values) {
  const size = values.length;
  const augmented = matrix.map((row, index) => [...row, values[index]]);
  for (let column = 0; column < size; column += 1) {
    let pivot = column;
    for (let row = column + 1; row < size; row += 1) {
      if (Math.abs(augmented[row][column]) > Math.abs(augmented[pivot][column])) {
        pivot = row;
      }
    }
    if (Math.abs(augmented[pivot][column]) < 1e-10) {
      throw new Error("Tọa độ khung ảnh tham chiếu không hợp lệ.");
    }
    [augmented[column], augmented[pivot]] = [augmented[pivot], augmented[column]];
    const divisor = augmented[column][column];
    for (let index = column; index <= size; index += 1) {
      augmented[column][index] /= divisor;
    }
    for (let row = 0; row < size; row += 1) {
      if (row === column) continue;
      const factor = augmented[row][column];
      for (let index = column; index <= size; index += 1) {
        augmented[row][index] -= factor * augmented[column][index];
      }
    }
  }
  return augmented.map((row) => row[size]);
}

function solveReferenceTransform(polygon, pixels) {
  if (polygon.length !== pixels.length || polygon.length < 4) {
    throw new Error("Khung ảnh tham chiếu thiếu các điểm tọa độ.");
  }
  const projected = polygon.map(([latitude, longitude], index) => {
    const [x, y] = projectMercator(latitude, longitude);
    return { x, y, px: pixels[index][0], py: pixels[index][1] };
  });
  const centerX = projected.reduce((sum, point) => sum + point.x, 0) / projected.length;
  const centerY = projected.reduce((sum, point) => sum + point.y, 0) / projected.length;
  const scale = Math.sqrt(
    projected.reduce(
      (sum, point) =>
        sum + (point.x - centerX) ** 2 + (point.y - centerY) ** 2,
      0
    ) / projected.length
  );
  if (!Number.isFinite(scale) || scale < 1e-6) {
    throw new Error("Các tọa độ khung ảnh tham chiếu quá gần nhau.");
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
  rows.forEach((row, rowIndex) => {
    for (let i = 0; i < 8; i += 1) {
      right[i] += row[i] * values[rowIndex];
      for (let j = 0; j < 8; j += 1) {
        normal[i][j] += row[i] * row[j];
      }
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
  if (Math.max(...errors) > 2) {
    throw new Error("Các điểm ảnh tham chiếu không tạo được khung ổn định.");
  }
  const [a, b, c, d, e, f, g, h] = matrix;
  const determinant =
    a * (e - f * h) - b * (d - f * g) + c * (d * h - e * g);
  if (Math.abs(determinant) < 1e-12) {
    throw new Error("Không thể đảo phép chiếu của khung ảnh tham chiếu.");
  }
  const inverse = [
    (e - f * h) / determinant,
    (c * h - b) / determinant,
    (b * f - c * e) / determinant,
    (f * g - d) / determinant,
    (a - c * g) / determinant,
    (c * d - a * f) / determinant,
    (d * h - e * g) / determinant,
    (b * g - a * h) / determinant,
    (a * e - b * d) / determinant
  ];
  return { centerX, centerY, scale, inverse };
}

function cropToReferenceFrame(source, polygon, calibration, referenceFrame) {
  const width = source.videoWidth || source.width;
  const height = source.videoHeight || source.height;
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    throw new Error("Luồng tab chưa cung cấp kích thước ảnh hợp lệ.");
  }
  const signatureMatches =
    JSON.stringify(calibration.polygon) === JSON.stringify(polygon);
  if (!signatureMatches) {
    throw new Error("Đa giác đã thay đổi; cần hiệu chuẩn lại trước khi chụp.");
  }
  if (
    !referenceFrame ||
    referenceFrame.coordinateFrameVersion !== 3 ||
    JSON.stringify(referenceFrame.polygon) !== JSON.stringify(polygon) ||
    !Array.isArray(calibration.anchors) ||
    calibration.anchors.length !== polygon.length
  ) {
    throw new Error("Khung ảnh tham chiếu không khớp với đa giác đã chọn.");
  }

  const sourcePoints = polygon.map(([latitude, longitude]) => {
    const [mx, my] = projectMercator(latitude, longitude);
    return mapToPixel(mx, my, calibration.transform, width, height, calibration);
  });
  const left = Math.floor(Math.min(...sourcePoints.map(([x]) => x)));
  const top = Math.floor(Math.min(...sourcePoints.map(([, y]) => y)));
  const right = Math.ceil(Math.max(...sourcePoints.map(([x]) => x))) + 1;
  const bottom = Math.ceil(Math.max(...sourcePoints.map(([, y]) => y))) + 1;
  const candidateBounds = {
    left,
    top,
    width: right - left,
    height: bottom - top
  };
  const cropBounds = referenceFrame.cropBounds || candidateBounds;
  if (
    !Number.isInteger(cropBounds.left) ||
    !Number.isInteger(cropBounds.top) ||
    !Number.isInteger(cropBounds.width) ||
    !Number.isInteger(cropBounds.height) ||
    cropBounds.width <= 0 ||
    cropBounds.height <= 0
  ) {
    throw new Error("Khung cắt ảnh tham chiếu không hợp lệ.");
  }
  if (
    Math.max(
      Math.abs(candidateBounds.left - cropBounds.left),
      Math.abs(candidateBounds.top - cropBounds.top),
      Math.abs(candidateBounds.width - cropBounds.width),
      Math.abs(candidateBounds.height - cropBounds.height)
    ) > 2
  ) {
    throw new Error(
      "Khung cắt đã thay đổi. Hãy khôi phục đúng kích thước cửa sổ và góc nhìn."
    );
  }
  if (
    cropBounds.left < 0 ||
    cropBounds.top < 0 ||
    cropBounds.left + cropBounds.width > width ||
    cropBounds.top + cropBounds.height > height
  ) {
    throw new Error(
      "Đa giác không nằm trọn trong ảnh tab. Hãy điều chỉnh góc nhìn rồi hiệu chuẩn lại."
    );
  }

  const canvas = document.createElement("canvas");
  canvas.width = cropBounds.width;
  canvas.height = cropBounds.height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Không khởi tạo được canvas để cắt ảnh.");
  context.beginPath();
  sourcePoints.forEach(([x, y], index) => {
    const cropX = x - cropBounds.left;
    const cropY = y - cropBounds.top;
    if (index === 0) context.moveTo(cropX, cropY);
    else context.lineTo(cropX, cropY);
  });
  context.closePath();
  context.clip();
  context.drawImage(
    source,
    cropBounds.left,
    cropBounds.top,
    cropBounds.width,
    cropBounds.height,
    0,
    0,
    cropBounds.width,
    cropBounds.height
  );
  const cropPoints = sourcePoints.map(([x, y]) => [
    Number((x - cropBounds.left).toFixed(2)),
    Number((y - cropBounds.top).toFixed(2))
  ]);
  return {
    canvas,
    cropBounds,
    cropPoints,
    outputSize: [cropBounds.width, cropBounds.height]
  };
}

// Ma nhan dang anh (FNV-1a 32 bit tren RGB cua 1/4 so pixel): hai anh giong het nhau cho cung ma
function frameHash(canvas) {
  const context = canvas.getContext("2d");
  const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
  let hash = 0x811c9dc5;
  for (let index = 0; index < data.length; index += 16) {
    for (let channel = 0; channel < 3; channel += 1) {
      hash ^= data[index + channel];
      hash = Math.imul(hash, 0x01000193) >>> 0;
    }
  }
  return `${canvas.width}x${canvas.height}-${hash.toString(16).padStart(8, "0")}`;
}

async function captureFrame(polygon, captureInfo) {
  if (!captureStream || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
    throw new Error("Luồng tab chưa sẵn sàng; đợi vài giây rồi thử lại.");
  }
  const calibrationResult = await chrome.runtime.sendMessage({
    type: "GET_CALIBRATION"
  });
  if (!calibrationResult?.calibration) {
    throw new Error(calibrationResult?.error || "Chưa có dữ liệu hiệu chuẩn.");
  }
  const { calibration } = calibrationResult;
  const { canvas, cropBounds, cropPoints, outputSize } = cropToReferenceFrame(
    video,
    polygon,
    calibration,
    calibrationResult.referenceFrame
  );
  const imageDataUrl = canvas.toDataURL("image/png");
  const saveResult = await chrome.runtime.sendMessage({
    type: "SCREENSHOT_READY",
    frameHash: frameHash(canvas),
    captureInfo: captureInfo || null,
    tabId: currentTabId,
    imageDataUrl,
    polygon,
    points: cropPoints,
    cropBounds,
    outputSize,
    calibrationMaxFitErrorPixels: calibration.maxFitErrorPixels
  });
  if (!saveResult?.ok) {
    throw new Error(saveResult?.error || "Không lưu được ảnh chụp.");
  }
}

async function startCapture(message) {
  await stopCapture();
  captureStream = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: message.streamId
      }
    }
  });
  const startedStream = captureStream;
  startedStream.getTracks().forEach((track) => {
    track.addEventListener("ended", () => {
      if (captureStream !== startedStream) return;
      chrome.runtime.sendMessage({ type: "CAPTURE_ENDED" }).catch((error) => {
        console.error("Could not report that tab capture ended:", error);
      });
    });
  });
  currentTabId = message.tabId;
  video.srcObject = captureStream;
  await video.play();
  if (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(
        () => reject(new Error("Quá thời gian chờ luồng tab sẵn sàng.")),
        10000
      );
      video.addEventListener(
        "loadeddata",
        () => {
          clearTimeout(timeout);
          resolve();
        },
        { once: true }
      );
    });
  }
  return { ok: true };
}

async function stopCapture() {
  const streamToStop = captureStream;
  captureStream = null;
  video.srcObject = null;
  currentTabId = null;
  if (streamToStop) {
    streamToStop.getTracks().forEach((track) => track.stop());
  }
  await new Promise((resolve) => setTimeout(resolve, 150));
  return { ok: true };
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.target !== "offscreen") return false;
  const operation = (async () => {
    switch (message.type) {
      case "START_CAPTURE":
        return startCapture(message);
      case "CAPTURE_NOW":
        await captureFrame(message.polygon, message.captureInfo);
        return { ok: true };
      case "STOP_CAPTURE":
        return stopCapture();
      default:
        return { ok: false, error: "Lệnh chụp không được hỗ trợ." };
    }
  })();
  operation
    .then(sendResponse)
    .catch((error) =>
      sendResponse({ ok: false, error: error?.message || String(error) })
    );
  return true;
});
