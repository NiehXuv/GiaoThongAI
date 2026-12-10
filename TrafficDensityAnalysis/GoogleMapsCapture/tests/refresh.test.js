// Kiem thu 2.5.0: tai lai tab truoc moi lan chup dinh ky va danh dau anh lap
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const MAP_URL = "https://www.google.com/maps/@10.7799835,106.7029485,17z/data=!5m1!1e1";

function createWorker({ storage = {}, statusSequence = ["loading", "complete"] } = {}) {
  const storageData = { ...storage };
  const calls = { reload: 0, offscreen: [], downloads: [], tabUpdates: [] };
  let clock = 1_000_000;
  let getCount = 0;
  class FakeDate extends Date {
    static now() {
      return clock;
    }
  }
  const listeners = { addListener() {} };
  const sandbox = {
    URL,
    Date: FakeDate,
    console,
    setTimeout(fn, ms) {
      clock += ms || 0;
      Promise.resolve().then(fn);
      return 0;
    },
    chrome: {
      runtime: {
        onMessage: listeners,
        onStartup: listeners,
        getURL: (url) => url,
        async sendMessage(message) {
          calls.offscreen.push(message);
          return { ok: true };
        }
      },
      offscreen: {
        async hasDocument() {
          return true;
        }
      },
      alarms: { onAlarm: listeners, async clear() {} },
      downloads: {
        async download(options) {
          calls.downloads.push(options);
        }
      },
      tabs: {
        onRemoved: listeners,
        onUpdated: listeners,
        async reload() {
          calls.reload += 1;
          getCount = 0;
        },
        async get(tabId) {
          const status = statusSequence[Math.min(getCount, statusSequence.length - 1)];
          getCount += 1;
          return { id: tabId, status, url: MAP_URL };
        },
        async update(tabId, props) {
          calls.tabUpdates.push([tabId, props]);
        }
      },
      storage: {
        local: {
          async get(keys) {
            const requested = Array.isArray(keys) ? keys : [keys];
            return Object.fromEntries(requested.map((key) => [key, storageData[key]]));
          },
          async set(values) {
            Object.assign(storageData, values);
          },
          async remove(key) {
            delete storageData[key];
          }
        }
      }
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "service_worker.js"), "utf8"), sandbox);
  return { sandbox, storageData, calls, elapsed: () => clock - 1_000_000 };
}

const calibration = {
  polygon: [],
  mapView: [10.7799835, 106.7029485, 17],
  mapUrl: MAP_URL,
  cameraPresetVersion: 3
};

test("periodic capture reloads the Maps tab, waits, then captures with refresh info", async () => {
  const { sandbox, calls, elapsed } = createWorker({
    storage: {
      captureState: { running: true, tabId: 5, intervalMinutes: 5 },
      polygon: [],
      calibration,
      refreshWaitSeconds: 12
    }
  });
  const result = await sandbox.periodicCapture();

  assert.equal(result.refreshed, true);
  assert.equal(calls.reload, 1);
  const capture = calls.offscreen.find((m) => m.type === "CAPTURE_NOW");
  assert.ok(capture, "phai gui lenh chup");
  assert.equal(capture.captureInfo.trigger, "alarm");
  assert.equal(capture.captureInfo.refreshedBeforeCapture, true);
  assert.equal(capture.captureInfo.refreshWaitSeconds, 12);
  assert.ok(elapsed() >= 12000, "phai doi lop giao thong ve xong truoc khi chup");
});

test("periodic capture can be switched to no-reload mode", async () => {
  const { sandbox, calls } = createWorker({
    storage: {
      captureState: { running: true, tabId: 5, intervalMinutes: 5 },
      polygon: [],
      calibration,
      refreshBeforeCapture: false
    }
  });
  await sandbox.periodicCapture();
  assert.equal(calls.reload, 0);
  const capture = calls.offscreen.find((m) => m.type === "CAPTURE_NOW");
  assert.equal(capture.captureInfo.refreshedBeforeCapture, false);
});

test("a page that never finishes loading skips the capture and reports an error", async () => {
  const { sandbox, calls, storageData } = createWorker({
    storage: {
      captureState: { running: true, tabId: 5, intervalMinutes: 5 },
      polygon: [],
      calibration
    },
    statusSequence: ["loading"]
  });
  await sandbox.periodicCapture();
  assert.equal(calls.offscreen.some((m) => m.type === "CAPTURE_NOW"), false);
  assert.match(storageData.lastCaptureError, /không tải lại xong/);
});

test("wait time is clamped to 5-25 seconds", () => {
  const { sandbox } = createWorker();
  assert.equal(sandbox.normalizeRefreshWaitSeconds(2), 5);
  assert.equal(sandbox.normalizeRefreshWaitSeconds(60), 25);
  assert.equal(sandbox.normalizeRefreshWaitSeconds("abc"), 15);
});

function metadataOf(download) {
  return JSON.parse(decodeURIComponent(download.url.split(",").slice(1).join(",")));
}

test("metadata records refresh info, frame hash and repeated frames", async () => {
  const { sandbox, calls, storageData } = createWorker({ storage: { calibration } });
  const base = {
    imageDataUrl: "data:image/png;base64,AAAA",
    polygon: [],
    points: [],
    cropBounds: {},
    outputSize: [10, 10],
    tabId: 5
  };
  await sandbox.saveScreenshot({
    ...base,
    frameHash: "10x10-aaaa",
    captureInfo: { trigger: "alarm", refreshedBeforeCapture: true, refreshWaitSeconds: 15 }
  });
  await sandbox.saveScreenshot({
    ...base,
    frameHash: "10x10-aaaa",
    captureInfo: { trigger: "manual", refreshedBeforeCapture: false }
  });
  const metas = calls.downloads.filter((d) => d.filename.endsWith(".json")).map(metadataOf);
  assert.equal(metas[0].refreshedBeforeCapture, true);
  assert.equal(metas[0].sameAsPreviousFrame, false);
  assert.equal(metas[0].extensionVersion, "2.5.0");
  assert.equal(metas[1].sameAsPreviousFrame, true);
  assert.equal(metas[1].refreshedBeforeCapture, false);
  assert.match(storageData.lastCaptureError, /giống hệt/);
});
