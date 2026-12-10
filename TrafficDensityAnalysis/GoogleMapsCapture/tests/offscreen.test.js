const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "offscreen.js");
const polygon = [
  [0.0001, -0.0001],
  [0, -0.0002],
  [-0.0001, -0.0001],
  [-0.0001, 0.0001],
  [0.0001, 0.0001],
  [0.0001, 0]
];

function createCropContext() {
  const events = [];
  const drawingContext = {
    beginPath() {
      events.push(["beginPath"]);
    },
    moveTo(x, y) {
      events.push(["moveTo", x, y]);
    },
    lineTo(x, y) {
      events.push(["lineTo", x, y]);
    },
    closePath() {
      events.push(["closePath"]);
    },
    clip() {
      events.push(["clip"]);
    },
    drawImage(...args) {
      events.push(["drawImage", ...args]);
    }
  };
  let canvas;
  const sandbox = {
    document: {
      getElementById() {
        return {};
      },
      createElement() {
        canvas = {
          width: 0,
          height: 0,
          getContext() {
            return drawingContext;
          }
        };
        return canvas;
      }
    },
    chrome: { runtime: { onMessage: { addListener() {} } } }
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(sourcePath, "utf8"), sandbox);
  return {
    events,
    getCanvas: () => canvas,
    crop: sandbox.cropToReferenceFrame
  };
}

function createCalibration() {
  return {
    polygon,
    anchors: polygon.map(() => [0, 0]),
    width: 100,
    height: 100,
    transform: {
      centerX: 0,
      centerY: 0,
      scale: 1,
      matrix: [0.1, 0, 50, 0, 0.1, 50, 0, 0]
    }
  };
}

test("crop copies the source bbox without scaling and clips to the polygon", () => {
  const { crop, events, getCanvas } = createCropContext();
  const source = { width: 100, height: 100 };
  const result = crop(source, polygon, createCalibration(), {
    polygon,
    coordinateFrameVersion: 3
  });
  const canvas = getCanvas();
  const draw = events.find(([name]) => name === "drawImage");

  assert.equal(canvas.width, result.outputSize[0]);
  assert.equal(canvas.height, result.outputSize[1]);
  assert.ok(events.some(([name]) => name === "clip"));
  assert.deepEqual(draw.slice(2), [
    result.cropBounds.left,
    result.cropBounds.top,
    canvas.width,
    canvas.height,
    0,
    0,
    canvas.width,
    canvas.height
  ]);
});

test("crop keeps the reference bbox fixed and rejects excessive drift", () => {
  const { crop } = createCropContext();
  const source = { width: 100, height: 100 };
  const calibration = createCalibration();
  const referenceFrame = { polygon, coordinateFrameVersion: 3 };
  const firstCrop = crop(source, polygon, calibration, referenceFrame);
  const lockedFrame = { ...referenceFrame, cropBounds: firstCrop.cropBounds };

  assert.doesNotThrow(() => crop(source, polygon, calibration, lockedFrame));
  const shiftedCalibration = {
    ...calibration,
    transform: {
      ...calibration.transform,
      matrix: [0.1, 0, 53, 0, 0.1, 50, 0, 0]
    }
  };
  assert.throws(
    () => crop(source, polygon, shiftedCalibration, lockedFrame),
    (error) => error.message.startsWith("Khung")
  );
});

test("frame hash is stable for identical pixels and changes when a pixel changes", () => {
  const sandbox = {
    document: { getElementById() { return {}; }, createElement() { return {}; } },
    chrome: { runtime: { onMessage: { addListener() {} } } }
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(sourcePath, "utf8"), sandbox);
  const makeCanvas = (pixels) => ({
    width: 4,
    height: 4,
    getContext() {
      return { getImageData: () => ({ data: pixels }) };
    }
  });
  const a = new Uint8ClampedArray(64).fill(120);
  const b = new Uint8ClampedArray(64).fill(120);
  const c = new Uint8ClampedArray(64).fill(120);
  c[0] = 200;
  assert.equal(sandbox.frameHash(makeCanvas(a)), sandbox.frameHash(makeCanvas(b)));
  assert.notEqual(sandbox.frameHash(makeCanvas(a)), sandbox.frameHash(makeCanvas(c)));
});
