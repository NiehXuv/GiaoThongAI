const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "service_worker.js");

function createWorkerContext(initialStorage = {}) {
  const storageData = { ...initialStorage };
  let updatedTabs = 0;
  const listeners = { addListener() {} };
  const sandbox = {
    URL,
    chrome: {
      runtime: {
        onMessage: listeners,
        onStartup: listeners,
        getURL: (url) => url
      },
      alarms: { onAlarm: listeners },
      tabs: {
        onRemoved: listeners,
        onUpdated: listeners,
        async get(tabId) {
          return {
            id: tabId,
            status: "complete",
            url: "https://www.google.com/maps/@10.7799835,106.7029485,17z/data=!5m1!1e1"
          };
        },
        async update() {
          updatedTabs += 1;
        }
      },
      storage: {
        local: {
          async get(keys) {
            const requested = Array.isArray(keys) ? keys : [keys];
            return Object.fromEntries(
              requested.map((key) => [key, storageData[key]])
            );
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
  vm.runInContext(fs.readFileSync(sourcePath, "utf8"), sandbox);
  return {
    sandbox,
    storageData,
    getUpdatedTabs: () => updatedTabs
  };
}

test("saving calibration invalidates the old reference and queues a new one", async () => {
  const { sandbox, storageData } = createWorkerContext({
    referenceFrame: { coordinateFrameVersion: 3 },
    pendingCalibration: { image: "data:image/png;base64," }
  });

  await sandbox.handleMessage({
    type: "SAVE_CALIBRATION",
    calibration: { polygon: [], mapView: [10.7799835, 106.7029485, 17] }
  });

  assert.equal(storageData.calibration.cameraPresetVersion, 3);
  assert.equal(storageData.referenceCapturePending, true);
  assert.equal(storageData.referenceFrame, null);
  assert.equal("pendingCalibration" in storageData, false);
});

test("legacy reference frames are not reused for a saved calibration", async () => {
  const { sandbox } = createWorkerContext();
  const polygon = vm.runInContext("DEFAULT_POLYGON", sandbox);
  const mapView = [10.7799835, 106.7029485, 17];
  const calibration = {
    polygon,
    anchors: polygon.map(() => [0, 0]),
    transform: { centerX: 0, centerY: 0, scale: 1, matrix: [] },
    width: 100,
    height: 100,
    mapView,
    cameraPresetVersion: 3
  };
  await sandbox.chrome.storage.local.set({
    calibration,
    referenceFrame: {
      polygon,
      mapView: [10.7799835, 106.7029485, 17, "z", 0, 0, 0],
      coordinateFrameVersion: 3,
      cropBounds: { left: 1, top: 1, width: 10, height: 10 }
    }
  });

  const response = await sandbox.handleMessage({ type: "GET_CALIBRATION" });

  assert.equal(response.referenceFrame.coordinateFrameVersion, 3);
  assert.equal("cropBounds" in response.referenceFrame, false);
});

test("start keeps an already-correct Maps tab open", async () => {
  const { sandbox, getUpdatedTabs } = createWorkerContext();
  const calibration = {
    mapView: [10.7799835, 106.7029485, 17],
    mapUrl: "https://www.google.com/maps/@10.7799835,106.7029485,17z/data=!5m1!1e1"
  };

  const tab = await sandbox.restoreCalibratedMapView(7, calibration);

  assert.equal(tab.id, 7);
  assert.equal(getUpdatedTabs(), 0);
});
