const ALARM_NAME = "google-maps-periodic-capture";
const EXTENSION_VERSION = "2.5.0";
// 2.5.0: tab Maps chay nen khong tu cap nhat lop giao thong (du lieu 17-19/11: 264 anh nhung chi 30 anh khac nhau).
// Truoc moi lan chup dinh ky, tai lai tab va doi lop giao thong ve xong; ghi lai trong JSON anh co duoc tai moi khong.
const DEFAULT_REFRESH_BEFORE_CAPTURE = true;
const DEFAULT_REFRESH_WAIT_SECONDS = 15;
const MIN_REFRESH_WAIT_SECONDS = 5;
const MAX_REFRESH_WAIT_SECONDS = 25;   // giu duoi 30 s de service worker khong bi tat giua chung
const PAGE_LOAD_TIMEOUT_MS = 30000;
let periodicCaptureRunning = false;
const OFFSCREEN_URL = "offscreen.html";
const POLYGON_PRESET_VERSION = 1;
const CALIBRATION_CAMERA_VERSION = 3;
const CALIBRATION_MAP_URL =
  "https://www.google.com/maps/@10.7797183,106.7024896,17.25z/data=!5m1!1e1";
const DEFAULT_POLYGON = [
  [10.779565911463768, 106.69480184317257],
  [10.775580592035643, 106.69901354352427],
  [10.779198355743814, 106.70242820931821],
  [10.782761422626416, 106.7020056020773],
  [10.783507247167986, 106.70107892236823],
  [10.783175646782215, 106.69807631870816]
];
const REFERENCE_FRAME = {
  polygon: DEFAULT_POLYGON,
  coordinateFrameVersion: 3
};
let startQueue = Promise.resolve();

function extensionStorage() {
  if (!chrome.storage?.local) {
    throw new Error(
      "Cốc Cốc chưa cấp quyền Storage cho tiện ích. Mở coccoc://extensions, " +
        "tải lại tiện ích, rồi kiểm tra quyền storage trong manifest."
    );
  }
  return chrome.storage.local;
}

function isMapsTab(tab) {
  try {
    const url = new URL(tab.url);
    return (
      (url.hostname === "google.com" ||
        url.hostname.endsWith(".google.com")) &&
      url.pathname.startsWith("/maps")
    );
  } catch {
    return false;
  }
}

function getMapViewSignature(url) {
  const parsedUrl = new URL(url);
  const match = parsedUrl.pathname.match(
    /\/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)([a-z]?)(?:,(-?\d+(?:\.\d+)?)y,(-?\d+(?:\.\d+)?)h,(-?\d+(?:\.\d+)?)t)?(?:\/|,|$)/
  );
  return match
    ? [
        Number(match[1]),
        Number(match[2]),
        Number(match[3]),
        match[4] || "z",
        Number(match[5] || 0),
        Number(match[6] || 0),
        Number(match[7] || 0)
      ]
    : [parsedUrl.origin, parsedUrl.pathname, parsedUrl.search];
}

function mapViewsMatch(first, second) {
  if (!Array.isArray(first) || !Array.isArray(second) || first.length !== second.length) {
    return false;
  }
  return first.every((value, index) => {
    const expected = second[index];
    if (typeof value === "string" || typeof expected === "string") {
      return value === expected;
    }
    const tolerance = index === 2 ? 0.001 : 1e-6;
    return Number.isFinite(value) && Number.isFinite(expected) &&
      Math.abs(value - expected) <= tolerance;
  });
}

function getCalibrationMapView(calibration) {
  if (
    Array.isArray(calibration.mapView) &&
    calibration.mapView.length === 3 &&
    calibration.mapView.every(Number.isFinite)
  ) {
    return [...calibration.mapView, "z", 0, 0, 0];
  }
  if (
    Array.isArray(calibration.mapView) &&
    calibration.mapView.length === 5 &&
    calibration.mapView.every(Number.isFinite)
  ) {
    return [
      calibration.mapView[0],
      calibration.mapView[1],
      calibration.mapView[2],
      "z",
      calibration.mapView[3],
      calibration.mapView[4],
      0
    ];
  }
  return calibration.mapView;
}

function getCalibrationSignature(calibration) {
  return JSON.stringify({
    polygon: calibration.polygon,
    anchors: calibration.anchors,
    transform: calibration.transform,
    width: calibration.width,
    height: calibration.height,
    mapView: getCalibrationMapView(calibration),
    cameraPresetVersion: calibration.cameraPresetVersion
  });
}

async function restoreCalibratedMapView(tabId, calibration) {
  const mapView = getCalibrationMapView(calibration);
  const mapUrl =
    calibration.mapUrl ||
    CALIBRATION_MAP_URL;
  const currentTab = await chrome.tabs.get(tabId);
  if (
    currentTab.status === "complete" &&
    mapViewsMatch(getMapViewSignature(currentTab.url), mapView)
  ) {
    return currentTab;
  }
  if (!mapUrl) {
    throw new Error(
      "Thiếu URL khung bản đồ đã lưu. Hãy hiệu chuẩn lại một lần trên tab Maps."
    );
  }
  await chrome.tabs.update(tabId, { url: mapUrl });
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    const tab = await chrome.tabs.get(tabId);
    if (
      tab.status === "complete" &&
      mapViewsMatch(getMapViewSignature(tab.url), mapView)
    ) {
      await new Promise((resolve) => setTimeout(resolve, 3000));
      const loadedTab = await chrome.tabs.get(tabId);
      if (
        mapViewsMatch(getMapViewSignature(loadedTab.url), mapView)
      ) {
        return loadedTab;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(
    "Không thể khôi phục vị trí và mức zoom đã hiệu chuẩn trong 30 giây."
  );
}

function sleep(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function normalizeRefreshWaitSeconds(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return DEFAULT_REFRESH_WAIT_SECONDS;
  return Math.round(
    Math.min(MAX_REFRESH_WAIT_SECONDS, Math.max(MIN_REFRESH_WAIT_SECONDS, seconds))
  );
}

async function getRefreshSettings() {
  const { refreshBeforeCapture, refreshWaitSeconds } = await extensionStorage().get([
    "refreshBeforeCapture",
    "refreshWaitSeconds"
  ]);
  return {
    refreshBeforeCapture:
      refreshBeforeCapture === undefined
        ? DEFAULT_REFRESH_BEFORE_CAPTURE
        : Boolean(refreshBeforeCapture),
    refreshWaitSeconds: normalizeRefreshWaitSeconds(
      refreshWaitSeconds === undefined ? DEFAULT_REFRESH_WAIT_SECONDS : refreshWaitSeconds
    )
  };
}

// Tai lai tab Maps, doi trang tai xong, khoi phuc dung khung neu Maps doi URL, roi doi lop giao thong ve xong.
// Trong luc doi van goi API tabs.get de service worker khong bi coi la ranh roi.
async function reloadMapsTabAndWait(tabId, calibration, waitSeconds) {
  const startedAt = Date.now();
  await chrome.tabs.reload(tabId);
  let sawLoading = false;
  let loaded = false;
  while (Date.now() - startedAt < PAGE_LOAD_TIMEOUT_MS) {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === "loading") sawLoading = true;
    if (tab.status === "complete" && (sawLoading || Date.now() - startedAt > 2000)) {
      loaded = true;
      break;
    }
    await sleep(250);
  }
  if (!loaded) {
    throw new Error("Tab Maps không tải lại xong trong 30 giây; bỏ qua lần chụp này.");
  }
  const reloadedTab = await chrome.tabs.get(tabId);
  if (
    !mapViewsMatch(
      getCalibrationMapView(calibration),
      getMapViewSignature(reloadedTab.url)
    )
  ) {
    await restoreCalibratedMapView(tabId, calibration);
  }
  const renderUntil = Date.now() + waitSeconds * 1000;
  while (Date.now() < renderUntil) {
    await chrome.tabs.get(tabId);
    await sleep(Math.min(500, Math.max(0, renderUntil - Date.now())));
  }
  return Date.now() - startedAt;
}

async function periodicCapture() {
  if (periodicCaptureRunning) return { skipped: true };
  periodicCaptureRunning = true;
  try {
    const storage = extensionStorage();
    const { captureState, polygon, calibration } = await storage.get([
      "captureState",
      "polygon",
      "calibration"
    ]);
    if (!captureState?.running) return { skipped: true };
    await verifyCaptureTab(captureState);
    const { refreshBeforeCapture, refreshWaitSeconds } = await getRefreshSettings();
    let refreshMilliseconds = null;
    if (refreshBeforeCapture) {
      refreshMilliseconds = await reloadMapsTabAndWait(
        captureState.tabId,
        calibration,
        refreshWaitSeconds
      );
      await verifyCaptureTab(captureState);
    }
    const response = await sendOffscreen({
      type: "CAPTURE_NOW",
      polygon,
      captureInfo: {
        trigger: "alarm",
        refreshedBeforeCapture: Boolean(refreshBeforeCapture),
        refreshWaitSeconds: refreshBeforeCapture ? refreshWaitSeconds : null,
        refreshMilliseconds
      }
    });
    if (!response?.ok) {
      await storage.set({
        lastCaptureError: response?.error || "Không chụp được ảnh định kỳ."
      });
    }
    return { skipped: false, refreshed: Boolean(refreshBeforeCapture) };
  } catch (error) {
    await extensionStorage().set({ lastCaptureError: error?.message || String(error) });
    return { skipped: false, error: error?.message || String(error) };
  } finally {
    periodicCaptureRunning = false;
  }
}

async function getActiveMapsTab() {
  const [tab] = await chrome.tabs.query({
    active: true,
    currentWindow: true
  });
  if (!tab?.id || tab.windowId == null || !isMapsTab(tab)) {
    throw new Error("Hãy mở tab Google Maps cần chụp rồi mở tiện ích tại tab đó.");
  }
  return tab;
}

async function ensureOffscreenDocument() {
  if (await chrome.offscreen.hasDocument()) return;
  await chrome.offscreen.createDocument({
    url: OFFSCREEN_URL,
    reasons: ["USER_MEDIA"],
    justification:
      "Keep a user-started Google Maps tab capture active while the user views other tabs."
  });
}

async function sendOffscreen(message) {
  await ensureOffscreenDocument();
  return chrome.runtime.sendMessage({ ...message, target: "offscreen" });
}

async function saveSettings(polygon, intervalMinutes, refreshOptions) {
  const values = { polygon, intervalMinutes };
  if (refreshOptions && refreshOptions.refreshBeforeCapture !== undefined) {
    values.refreshBeforeCapture = Boolean(refreshOptions.refreshBeforeCapture);
  }
  if (refreshOptions && refreshOptions.refreshWaitSeconds !== undefined) {
    values.refreshWaitSeconds = normalizeRefreshWaitSeconds(refreshOptions.refreshWaitSeconds);
  }
  await extensionStorage().set(values);
}

async function startCapture(message) {
  const operation = startQueue.then(() => startCaptureOnce(message));
  startQueue = operation.catch(() => {});
  return operation;
}

async function startCaptureOnce(message) {
  let tab = await getActiveMapsTab();
  const polygon = message.polygon || DEFAULT_POLYGON;
  const intervalMinutes = Number(message.intervalMinutes);
  if (!Number.isInteger(intervalMinutes) || intervalMinutes < 1 || intervalMinutes > 1440) {
    throw new Error("Chu kỳ chụp không hợp lệ (1–1440 phút).");
  }

  const { calibration } = await extensionStorage().get("calibration");
  if (
    !calibration ||
    JSON.stringify(calibration.polygon) !== JSON.stringify(polygon)
  ) {
    throw new Error(
      "Không tìm thấy hiệu chuẩn đã lưu cho đa giác này. Hãy khôi phục bản sao " +
        "dữ liệu tiện ích đã hiệu chuẩn hoặc hiệu chuẩn lại."
    );
  }
  if (calibration.cameraPresetVersion !== CALIBRATION_CAMERA_VERSION) {
    throw new Error(
      "Hiệu chuẩn đã lưu dùng camera Maps cũ. Hãy mở URL chuẩn mới, chọn " +
        "Hiệu chuẩn và chụp lại sáu điểm trước khi bắt đầu."
    );
  }
  tab = await restoreCalibratedMapView(tab.id, calibration);

  const { referenceFrame } = await extensionStorage().get("referenceFrame");
  const calibrationSignature = getCalibrationSignature(calibration);
  const needsReferenceCapture =
    !referenceFrame ||
    referenceFrame.coordinateFrameVersion !==
      REFERENCE_FRAME.coordinateFrameVersion ||
    JSON.stringify(referenceFrame.polygon) !== JSON.stringify(polygon) ||
    referenceFrame.calibrationSignature !== calibrationSignature ||
    !mapViewsMatch(
      referenceFrame.mapView,
      getCalibrationMapView(calibration)
    );
  if (needsReferenceCapture) {
    await extensionStorage().set({ referenceCapturePending: true });
  }

  await saveSettings(polygon, intervalMinutes, message);
  // Khong cho trinh duyet tu "dong bang" (discard) tab Maps de tiet kiem bo nho trong luc chup nen
  try {
    await chrome.tabs.update(tab.id, { autoDiscardable: false });
  } catch (error) {
    console.warn("Could not mark the Maps tab as non-discardable:", error);
  }
  await chrome.alarms.clear(ALARM_NAME);
  await extensionStorage().set({
    captureState: { running: false, tabId: null, intervalMinutes: null }
  });
  await ensureOffscreenDocument();
  await stopOffscreenStream();

  let started = false;
  try {
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        const streamId = await chrome.tabCapture.getMediaStreamId({
          targetTabId: tab.id
        });
        const response = await sendOffscreen({
          type: "START_CAPTURE",
          streamId,
          tabId: tab.id,
          polygon,
          intervalMinutes
        });
        if (!response?.ok) {
          throw new Error(
            response?.error || "Không khởi động được luồng chụp tab."
          );
        }
        started = true;
        break;
      } catch (error) {
        if (
          !String(error?.message).toLowerCase().includes("active stream") ||
          attempt > 0
        ) {
          throw error;
        }
        await stopOffscreenStream();
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
    }

    if (!started) {
      throw new Error(
        "Tab Maps vẫn đang có luồng chụp khác. Đã thử dọn luồng cũ; " +
          "hãy nhấn Dừng, chờ vài giây rồi thử lại. Nếu còn lỗi, hãy tải lại tiện ích."
      );
    }

    await extensionStorage().set({
      captureState: { running: true, tabId: tab.id, intervalMinutes }
    });
    await chrome.alarms.create(ALARM_NAME, {
      delayInMinutes: intervalMinutes,
      periodInMinutes: intervalMinutes
    });
    const captureResponse = await sendOffscreen({
      type: "CAPTURE_NOW",
      polygon,
      captureInfo: {
        trigger: "start",
        refreshedBeforeCapture: true,
        refreshWaitSeconds: null,
        refreshMilliseconds: null
      }
    });
    if (!captureResponse?.ok) {
      throw new Error(
        captureResponse?.error || "Luồng đã chạy nhưng chưa thể chụp ảnh đầu tiên."
      );
    }
    return { intervalMinutes };
  } catch (error) {
    if (started) await stopOffscreenStream();
    await chrome.alarms.clear(ALARM_NAME);
    await extensionStorage().set({
      captureState: { running: false, tabId: null, intervalMinutes: null }
    });
    if (String(error?.message).toLowerCase().includes("active stream")) {
      throw new Error(
        "Tab Maps vẫn đang có luồng chụp khác. Đã dọn luồng của tiện ích; " +
          "hãy nhấn Dừng, chờ vài giây rồi thử lại. Nếu còn lỗi, hãy tải lại tiện ích."
      );
    }
    throw error;
  }
}

async function stopOffscreenStream() {
  const response = await sendOffscreen({ type: "STOP_CAPTURE" });
  if (!response?.ok) {
    throw new Error(response?.error || "Không thể dừng luồng chụp cũ.");
  }
}

async function stopCapture() {
  await chrome.alarms.clear(ALARM_NAME);
  const response = await stopOffscreenStream();
  await extensionStorage().set({
    captureState: { running: false, tabId: null, intervalMinutes: null }
  });
  return response;
}

async function captureNow(polygon) {
  const storage = extensionStorage();
  const state = (await storage.get("captureState")).captureState;
  const activePolygon = polygon || (await storage.get("polygon")).polygon;
  if (!state?.running) {
    throw new Error("Chưa bắt đầu chụp. Hãy hiệu chuẩn rồi chọn Bắt đầu.");
  }
  await verifyCaptureTab(state);
  const response = await sendOffscreen({
    type: "CAPTURE_NOW",
    polygon: activePolygon,
    captureInfo: {
      trigger: "manual",
      refreshedBeforeCapture: false,
      refreshWaitSeconds: null,
      refreshMilliseconds: null
    }
  });
  if (!response?.ok) {
    throw new Error(response?.error || "Không thể chụp tab hiện tại.");
  }
}

async function verifyCaptureTab(state) {
  let tab;
  try {
    tab = await chrome.tabs.get(state.tabId);
  } catch {
    await stopCapture();
    throw new Error("Tab Maps đã đóng; đã dừng chụp tự động.");
  }
  if (!isMapsTab(tab)) {
    await stopCapture();
    throw new Error("Tab đã rời Google Maps; đã dừng chụp để tránh lưu nội dung khác.");
  }
  const { calibration } = await extensionStorage().get("calibration");
  if (
    !calibration?.mapView ||
    !mapViewsMatch(
      getCalibrationMapView(calibration),
      getMapViewSignature(tab.url)
    )
  ) {
    await stopCapture();
    throw new Error(
      "Khung Google Maps đã thay đổi; đã dừng để tránh ảnh sai vị trí. " +
        "Khôi phục đúng vị trí/zoom rồi hiệu chuẩn lại."
    );
  }
}

async function handleMessage(message) {
  switch (message.type) {
    case "GET_STATE": {
      const storage = extensionStorage();
      const {
        captureState,
        lastCaptureError,
        polygon,
        intervalMinutes,
        polygonPresetVersion
      } = await storage.get([
        "captureState",
        "lastCaptureError",
        "polygon",
        "intervalMinutes",
        "polygonPresetVersion"
      ]);
      let savedPolygon = polygon || DEFAULT_POLYGON;
      const savedIntervalMinutes = intervalMinutes || 5;
      const refreshSettings = await getRefreshSettings();
      if (polygonPresetVersion !== POLYGON_PRESET_VERSION) {
        savedPolygon = DEFAULT_POLYGON;
        await storage.set({
          polygon: savedPolygon,
          intervalMinutes: savedIntervalMinutes,
          polygonPresetVersion: POLYGON_PRESET_VERSION
        });
      } else if (!polygon || !intervalMinutes) {
        await storage.set({
          polygon: savedPolygon,
          intervalMinutes: savedIntervalMinutes
        });
      }
      return {
        ok: true,
        running: Boolean(captureState?.running),
        ...captureState,
        lastCaptureError,
        polygon: savedPolygon,
        intervalMinutes: savedIntervalMinutes,
        ...refreshSettings
      };
    }
    case "GET_PENDING_CALIBRATION": {
      const { pendingCalibration } =
        await extensionStorage().get("pendingCalibration");
      if (!pendingCalibration?.image || !pendingCalibration?.polygon) {
        throw new Error("Không tìm thấy ảnh bản đồ để hiệu chuẩn.");
      }
      return { pendingCalibration };
    }
    case "SAVE_CALIBRATION": {
      await extensionStorage().set({
        calibration: {
          ...message.calibration,
          cameraPresetVersion: CALIBRATION_CAMERA_VERSION
        },
        referenceCapturePending: true,
        referenceFrame: null,
        lastCaptureError: null
      });
      await extensionStorage().remove("pendingCalibration");
      return { ok: true };
    }
    case "GET_CALIBRATION": {
      const { calibration } = await extensionStorage().get("calibration");
      if (!calibration) throw new Error("Chưa có dữ liệu hiệu chuẩn.");
      const { referenceFrame: savedReferenceFrame } =
        await extensionStorage().get("referenceFrame");
      const canReuseSavedFrame =
        savedReferenceFrame?.coordinateFrameVersion ===
          REFERENCE_FRAME.coordinateFrameVersion &&
        JSON.stringify(savedReferenceFrame.polygon) ===
          JSON.stringify(calibration.polygon) &&
        savedReferenceFrame.calibrationSignature ===
          getCalibrationSignature(calibration) &&
        mapViewsMatch(
          savedReferenceFrame.mapView,
          getCalibrationMapView(calibration)
        );
      return {
        calibration,
        referenceFrame: canReuseSavedFrame
          ? savedReferenceFrame
          : REFERENCE_FRAME
      };
    }
    case "CALIBRATE": {
      const tab = await getActiveMapsTab();
      const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, {
        format: "png"
      });
      await saveSettings(message.polygon, message.intervalMinutes);
      await extensionStorage().set({
        pendingCalibration: {
          image: dataUrl,
          polygon: message.polygon,
          mapView: getMapViewSignature(tab.url),
          mapUrl: tab.url
        }
      });
      await chrome.tabs.create({
        url: chrome.runtime.getURL("calibrate.html")
      });
      return { ok: true };
    }
    case "START": {
      const result = await startCapture(message);
      return { ok: true, ...result };
    }
    case "CAPTURE_NOW":
      await captureNow(message.polygon);
      return { ok: true };
    case "STOP":
      await stopCapture();
      return { ok: true };
    case "SCREENSHOT_READY":
      await saveScreenshot(message);
      return { ok: true };
    case "CAPTURE_ERROR":
      await extensionStorage().set({ lastCaptureError: message.error });
      return { ok: true };
    case "CAPTURE_ENDED": {
      await chrome.alarms.clear(ALARM_NAME);
      const { refreshBeforeCapture } = await getRefreshSettings();
      await extensionStorage().set({
        captureState: { running: false, tabId: null, intervalMinutes: null },
        lastCaptureError:
          "Luồng chụp tab đã kết thúc. Hãy bắt đầu lại trên tab Maps." +
          (refreshBeforeCapture && periodicCaptureRunning
            ? " Luồng dừng đúng lúc tải lại trang: nếu lặp lại, hãy bỏ chọn " +
              "\"Tải lại trang trước mỗi lần chụp\" và để cửa sổ Maps luôn hiện trên màn hình."
            : "")
      });
      return { ok: true };
    }
    default:
      throw new Error("Yêu cầu không được hỗ trợ.");
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.target === "offscreen" && message.type !== "SCREENSHOT_READY") {
    return false;
  }
  handleMessage(message)
    .then((result) => sendResponse(result))
    .catch((error) =>
      sendResponse({ ok: false, error: error?.message || String(error) })
    );
  return true;
});

chrome.runtime.onStartup.addListener(() => {
  Promise.all([
    chrome.alarms.clear(ALARM_NAME),
    extensionStorage().set({
      captureState: { running: false, tabId: null, intervalMinutes: null },
      lastCaptureError:
        "Cốc Cốc vừa khởi động lại. Vùng chụp và hiệu chuẩn vẫn được lưu; " +
        "hãy mở đúng tab Maps rồi bấm Bắt đầu để tiếp tục."
    })
  ])
    .catch((error) =>
      console.error("Could not restore the capture state after startup:", error)
    );
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== ALARM_NAME) return;
  periodicCapture().catch((error) =>
    console.error("Periodic capture failed:", error)
  );
});

chrome.tabs.onRemoved.addListener((tabId) => {
  extensionStorage().get("captureState").then(({ captureState }) => {
    if (captureState?.running && captureState.tabId === tabId) {
      stopCapture().catch((error) => {
        extensionStorage().set({ lastCaptureError: error.message });
      });
    }
  });
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (!changeInfo.url || isMapsTab({ url: changeInfo.url })) return;
  extensionStorage().get("captureState").then(({ captureState }) => {
    if (captureState?.running && captureState.tabId === tabId) {
      stopCapture()
        .then(() =>
          extensionStorage().set({
            lastCaptureError:
              "Tab đã rời Google Maps; đã dừng chụp để tránh lưu nội dung khác."
          })
        )
        .catch((error) =>
          extensionStorage().set({ lastCaptureError: error.message })
        );
    }
  });
});

async function saveScreenshot(message) {
  const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
  const basename = `GoogleMapsTraffic/traffic_map_${timestamp}`;
  const { referenceCapturePending, calibration, lastFrameHash } =
    await extensionStorage().get(["referenceCapturePending", "calibration", "lastFrameHash"]);
  const captureInfo = message.captureInfo || {};
  const frameHash = message.frameHash || null;
  const sameAsPreviousFrame = Boolean(frameHash && lastFrameHash && frameHash === lastFrameHash);
  const isReferenceCapture = Boolean(referenceCapturePending);
  await chrome.downloads.download({
    url: message.imageDataUrl,
    filename: `${basename}.png`,
    conflictAction: "uniquify",
    saveAs: false
  });
  const metadata = {
    capturedAt: new Date().toISOString(),
    tabId: message.tabId,
    image: `${basename}.png`,
    polygon: message.polygon,
    polygonCropPixels: message.points,
    cropBoundsInSourcePixels: message.cropBounds,
    outputSizePixels: message.outputSize,
    coordinateFrameVersion: REFERENCE_FRAME.coordinateFrameVersion,
    isReferenceCapture,
    outsidePolygonIsTransparent: true,
    cameraPresetVersion: calibration.cameraPresetVersion,
    mapView: getCalibrationMapView(calibration),
    calibrationMaxFitErrorPixels: message.calibrationMaxFitErrorPixels,
    extensionVersion: EXTENSION_VERSION,
    captureTrigger: captureInfo.trigger || "unknown",
    refreshedBeforeCapture: Boolean(captureInfo.refreshedBeforeCapture),
    refreshWaitSeconds: captureInfo.refreshWaitSeconds ?? null,
    refreshMilliseconds: captureInfo.refreshMilliseconds ?? null,
    frameHash,
    sameAsPreviousFrame
  };
  await chrome.downloads.download({
    url: `data:application/json;charset=utf-8,${encodeURIComponent(
      JSON.stringify(metadata, null, 2)
    )}`,
    filename: `${basename}.json`,
    conflictAction: "uniquify",
    saveAs: false
  });
  if (isReferenceCapture) {
    await extensionStorage().set({
      referenceFrame: {
        polygon: message.polygon,
        mapView: getCalibrationMapView(calibration),
        coordinateFrameVersion: REFERENCE_FRAME.coordinateFrameVersion,
        calibrationSignature: getCalibrationSignature(calibration),
        polygonCropPixels: message.points,
        cropBounds: message.cropBounds,
        outputSize: message.outputSize,
        image: `${basename}.png`,
        metadata: `${basename}.json`,
        capturedAt: metadata.capturedAt
      },
      referenceCapturePending: false
    });
  }
  await extensionStorage().set({
    lastFrameHash: frameHash,
    lastCaptureError:
      sameAsPreviousFrame && !captureInfo.refreshedBeforeCapture
        ? "Ảnh vừa chụp giống hệt ảnh trước và trang chưa được tải lại: có thể là ảnh cũ."
        : null
  });
}
