const DEFAULT_POLYGON = [
  [10.779565911463768, 106.69480184317257],
  [10.775580592035643, 106.69901354352427],
  [10.779198355743814, 106.70242820931821],
  [10.782761422626416, 106.7020056020773],
  [10.783507247167986, 106.70107892236823],
  [10.783175646782215, 106.69807631870816]
];

const polygonInput = document.getElementById("polygon");
const intervalInput = document.getElementById("interval");
const statusElement = document.getElementById("status");
const refreshInput = document.getElementById("refresh");
const refreshWaitInput = document.getElementById("refresh-wait");

function showStatus(message, isError = false) {
  statusElement.textContent = message;
  statusElement.classList.toggle("error", isError);
}

function parsePolygon() {
  const rows = polygonInput.value.trim().split(/\r?\n/);
  if (rows.length < 3 || rows.length > 20) {
    throw new Error("Đa giác cần từ 3 đến 20 dòng tọa độ.");
  }
  return rows.map((row, index) => {
    const values = row.split(/[,\s]+/).filter(Boolean).map(Number);
    if (
      values.length !== 2 ||
      !Number.isFinite(values[0]) ||
      !Number.isFinite(values[1]) ||
      values[0] < -90 ||
      values[0] > 90 ||
      values[1] < -180 ||
      values[1] > 180
    ) {
      throw new Error(`Tọa độ ở dòng ${index + 1} không hợp lệ.`);
    }
    return values;
  });
}

function getSettings() {
  const polygon = parsePolygon();
  const intervalMinutes = Number(intervalInput.value);
  if (
    !Number.isInteger(intervalMinutes) ||
    intervalMinutes < 1 ||
    intervalMinutes > 1440
  ) {
    throw new Error("Chu kỳ chụp phải là số nguyên từ 1 đến 1440 phút.");
  }
  const refreshWaitSeconds = Number(refreshWaitInput.value);
  if (!Number.isInteger(refreshWaitSeconds) || refreshWaitSeconds < 5 || refreshWaitSeconds > 25) {
    throw new Error("Thời gian đợi sau khi tải lại phải là số nguyên từ 5 đến 25 giây.");
  }
  return {
    polygon,
    intervalMinutes,
    refreshBeforeCapture: refreshInput.checked,
    refreshWaitSeconds
  };
}

async function send(message) {
  const result = await chrome.runtime.sendMessage(message);
  if (!result?.ok) {
    throw new Error(result?.error || "Tiện ích không thể thực hiện thao tác.");
  }
  return result;
}

document.getElementById("calibrate").addEventListener("click", async () => {
  try {
    const settings = getSettings();
    showStatus("Đang chụp ảnh tab Maps để hiệu chuẩn...");
    await send({ type: "CALIBRATE", ...settings });
    showStatus("Đã mở trang hiệu chuẩn trong tab mới.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

document.getElementById("start").addEventListener("click", async () => {
  try {
    const settings = getSettings();
    showStatus("Đang dùng hiệu chuẩn đã lưu và chụp ảnh chuẩn...");
    const result = await send({ type: "START", ...settings });
    showStatus(
      `Đang chụp tab Maps nền mỗi ${result.intervalMinutes} phút` +
        (settings.refreshBeforeCapture
          ? `, tải lại trang và đợi ${settings.refreshWaitSeconds} s trước mỗi lần chụp.`
          : " (không tải lại trang: ảnh có thể là ảnh cũ nếu tab chạy nền).")
    );
  } catch (error) {
    showStatus(error.message, true);
  }
});

document.getElementById("capture-now").addEventListener("click", async () => {
  try {
    const { polygon } = getSettings();
    showStatus("Đang yêu cầu chụp...");
    await send({ type: "CAPTURE_NOW", polygon });
    showStatus("Đã yêu cầu chụp; ảnh sẽ được lưu vào Downloads.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

document.getElementById("stop").addEventListener("click", async () => {
  try {
    await send({ type: "STOP" });
    showStatus("Đã dừng chụp tự động.");
  } catch (error) {
    showStatus(error.message, true);
  }
});

async function initialize() {
  polygonInput.value = DEFAULT_POLYGON.map((point) => point.join(", ")).join("\n");
  intervalInput.value = 5;
  try {
    const state = await send({ type: "GET_STATE" });
    const polygon = state.polygon || DEFAULT_POLYGON;
    polygonInput.value = polygon.map((point) => point.join(", ")).join("\n");
    intervalInput.value = state.intervalMinutes || 5;
    refreshInput.checked = state.refreshBeforeCapture !== false;
    refreshWaitInput.value = state.refreshWaitSeconds || 15;
    if (state.running) {
      showStatus(
        `Đang chụp tab Maps nền mỗi ${state.intervalMinutes} phút.` +
          (state.lastCaptureError ? ` Lỗi gần nhất: ${state.lastCaptureError}` : "")
      );
    } else if (state.lastCaptureError) {
      showStatus(`Lỗi chụp gần nhất: ${state.lastCaptureError}`, true);
    }
  } catch (error) {
    showStatus(error.message, true);
  }
}

initialize().catch((error) => showStatus(error.message, true));
