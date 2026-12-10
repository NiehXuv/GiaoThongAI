import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.resolve(__dirname, '../public/models');
fs.mkdirSync(OUT_DIR, { recursive: true });

// ---------------------------------------------------------------------------
// Minimal deterministic GLB (glTF 2.0 binary) serializer for Node.js
// ---------------------------------------------------------------------------
function pad4(n) {
  return (n + 3) & ~3;
}

function packGLB(parts) {
  const chunks = [];
  let byteOffset = 0;

  const bufferViews = [];
  const accessors = [];
  const materials = [];
  const meshes = [];
  const nodes = [];

  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    const geo = part.geometry.index ? part.geometry.toNonIndexed() : part.geometry.clone();
    geo.computeVertexNormals();

    const posAttr = geo.getAttribute('position');
    const normAttr = geo.getAttribute('normal');
    const count = posAttr.count;

    const posArr = new Float32Array(count * 3);
    const normArr = new Float32Array(count * 3);
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;

    for (let k = 0; k < count; k++) {
      const x = posAttr.getX(k);
      const y = posAttr.getY(k);
      const z = posAttr.getZ(k);
      posArr[k * 3] = x;
      posArr[k * 3 + 1] = y;
      posArr[k * 3 + 2] = z;
      if (x < minX) minX = x; if (y < minY) minY = y; if (z < minZ) minZ = z;
      if (x > maxX) maxX = x; if (y > maxY) maxY = y; if (z > maxZ) maxZ = z;

      normArr[k * 3] = normAttr.getX(k);
      normArr[k * 3 + 1] = normAttr.getY(k);
      normArr[k * 3 + 2] = normAttr.getZ(k);
    }

    const posBytes = Buffer.from(posArr.buffer);
    const posViewIdx = bufferViews.length;
    bufferViews.push({ buffer: 0, byteOffset, byteLength: posBytes.byteLength, target: 34962 });
    chunks.push(posBytes);
    byteOffset += posBytes.byteLength;

    const normBytes = Buffer.from(normArr.buffer);
    const normViewIdx = bufferViews.length;
    bufferViews.push({ buffer: 0, byteOffset, byteLength: normBytes.byteLength, target: 34962 });
    chunks.push(normBytes);
    byteOffset += normBytes.byteLength;

    const posAccIdx = accessors.length;
    accessors.push({
      bufferView: posViewIdx,
      componentType: 5126,
      count,
      type: 'VEC3',
      min: [minX, minY, minZ],
      max: [maxX, maxY, maxZ],
    });

    const normAccIdx = accessors.length;
    accessors.push({
      bufferView: normViewIdx,
      componentType: 5126,
      count,
      type: 'VEC3',
    });

    const mat = part.material;
    const matIdx = materials.length;
    const gltfMat = {
      name: part.name,
      pbrMetallicRoughness: {
        baseColorFactor: mat.color ?? [1, 1, 1, 1],
        metallicFactor: mat.metalness ?? 0.25,
        roughnessFactor: mat.roughness ?? 0.45,
      },
    };
    if (mat.emissive) {
      gltfMat.emissiveFactor = mat.emissive;
    }
    materials.push(gltfMat);

    const meshIdx = meshes.length;
    meshes.push({
      name: part.name,
      primitives: [{ attributes: { POSITION: posAccIdx, NORMAL: normAccIdx }, material: matIdx }],
    });

    nodes.push({ name: part.name, mesh: meshIdx });
  }

  const binRaw = Buffer.concat(chunks);
  const binPadLen = pad4(binRaw.byteLength);
  const binChunk = Buffer.alloc(binPadLen, 0);
  binRaw.copy(binChunk);

  const gltf = {
    asset: { version: '2.0', generator: 'TrafficViz3D-SculptedLowPolyGen' },
    scene: 0,
    scenes: [{ nodes: nodes.map((_, idx) => idx) }],
    nodes,
    meshes,
    materials,
    accessors,
    bufferViews,
    buffers: [{ byteLength: binPadLen }],
  };

  const jsonRaw = Buffer.from(JSON.stringify(gltf), 'utf8');
  const jsonPadLen = pad4(jsonRaw.byteLength);
  const jsonChunk = Buffer.alloc(jsonPadLen, 0x20);
  jsonRaw.copy(jsonChunk);

  const totalLen = 12 + 8 + jsonPadLen + 8 + binPadLen;
  const header = Buffer.alloc(12);
  header.writeUInt32LE(0x46546c67, 0);
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(totalLen, 8);

  const jsonHdr = Buffer.alloc(8);
  jsonHdr.writeUInt32LE(jsonPadLen, 0);
  jsonHdr.writeUInt32LE(0x4e4f534a, 4);

  const binHdr = Buffer.alloc(8);
  binHdr.writeUInt32LE(binPadLen, 0);
  binHdr.writeUInt32LE(0x004e4942, 4);

  return Buffer.concat([header, jsonHdr, jsonChunk, binHdr, binChunk]);
}

// ---------------------------------------------------------------------------
// Geometry sculpting helpers (Forward = +Z, front bumper = 0, rear = -L, up = +Y)
// ---------------------------------------------------------------------------
function merge(geos) {
  const clean = geos.map((g) => {
    const ng = g.index ? g.toNonIndexed() : g.clone();
    if (!ng.getAttribute('normal')) ng.computeVertexNormals();
    if (ng.getAttribute('uv')) ng.deleteAttribute('uv');
    return ng;
  });
  return mergeGeometries(clean, false);
}

function pushTriOutward(arr, a, b, c, refCenter) {
  const abx = b[0] - a[0], aby = b[1] - a[1], abz = b[2] - a[2];
  const acx = c[0] - a[0], acy = c[1] - a[1], acz = c[2] - a[2];
  const nx = aby * acz - abz * acy;
  const ny = abz * acx - abx * acz;
  const nz = abx * acy - aby * acx;
  const mx = (a[0] + b[0] + c[0]) / 3 - refCenter[0];
  const my = (a[1] + b[1] + c[1]) / 3 - refCenter[1];
  const mz = (a[2] + b[2] + c[2]) / 3 - refCenter[2];
  if (nx * mx + ny * my + nz * mz >= 0) {
    arr.push(...a, ...b, ...c);
  } else {
    arr.push(...a, ...c, ...b);
  }
}

function pushQuadOutward(arr, a, b, c, d, refCenter) {
  pushTriOutward(arr, a, b, c, refCenter);
  pushTriOutward(arr, a, c, d, refCenter);
}

/**
 * Loft ordered Z-cross-sections into a sculpted solid with outward-facing triangles.
 * Each section: { z, y0, y1, w0, w1 } ordered from rear (-L) to front (0).
 */
function loftSections(sections) {
  const positions = [];
  const corners = (s) => [
    [-s.w0 * 0.5, s.y0, s.z], // 0: bottom-left
    [s.w0 * 0.5, s.y0, s.z],  // 1: bottom-right
    [s.w1 * 0.5, s.y1, s.z],  // 2: top-right
    [-s.w1 * 0.5, s.y1, s.z], // 3: top-left
  ];

  // Overall center for reliable cap normal orientation
  const midSec = sections[Math.floor(sections.length / 2)];
  const globalRef = [0, (midSec.y0 + midSec.y1) * 0.5, (sections[0].z + sections[sections.length - 1].z) * 0.5];

  for (let i = 0; i < sections.length - 1; i++) {
    const sA = sections[i];
    const sB = sections[i + 1];
    const a = corners(sA);
    const b = corners(sB);
    const segRef = [0, (sA.y0 + sA.y1 + sB.y0 + sB.y1) * 0.25, (sA.z + sB.z) * 0.5];

    // Bottom, Right, Top, Left faces
    pushQuadOutward(positions, a[0], a[1], b[1], b[0], segRef);
    pushQuadOutward(positions, a[1], a[2], b[2], b[1], segRef);
    pushQuadOutward(positions, a[2], a[3], b[3], b[2], segRef);
    pushQuadOutward(positions, a[3], a[0], b[0], b[3], segRef);
  }

  // Rear cap and Front cap
  const rC = corners(sections[0]);
  pushQuadOutward(positions, rC[0], rC[1], rC[2], rC[3], globalRef);

  const fC = corners(sections[sections.length - 1]);
  pushQuadOutward(positions, fC[0], fC[1], fC[2], fC[3], globalRef);

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.computeVertexNormals();
  return geo;
}

function box(w, h, l, x = 0, y = 0, z = 0) {
  const g = new THREE.BoxGeometry(w, h, l);
  g.translate(x, y, z);
  return g;
}

function wheelPair(zPos, halfTrack, radius, tireWidth) {
  const tires = [];
  const rims = [];
  for (const side of [-1, 1]) {
    const t = new THREE.CylinderGeometry(radius, radius, tireWidth, 14);
    t.rotateZ(Math.PI * 0.5);
    t.translate(side * (halfTrack - tireWidth * 0.48), radius, zPos);
    tires.push(t);

    const r = new THREE.CylinderGeometry(radius * 0.58, radius * 0.58, tireWidth + 0.025, 10);
    r.rotateZ(Math.PI * 0.5);
    r.translate(side * (halfTrack - tireWidth * 0.48), radius, zPos);
    rims.push(r);
  }
  return { tires, rims };
}

function singleWheel(zPos, radius, tireWidth) {
  const t = new THREE.CylinderGeometry(radius, radius, tireWidth, 14);
  t.rotateZ(Math.PI * 0.5);
  t.translate(0, radius, zPos);

  const r = new THREE.CylinderGeometry(radius * 0.58, radius * 0.58, tireWidth + 0.025, 10);
  r.rotateZ(Math.PI * 0.5);
  r.translate(0, radius, zPos);
  return { tire: t, rim: r };
}

function lightPair(wHalf, y, z, w = 0.28, h = 0.12, d = 0.06) {
  return [box(w, h, d, -wHalf, y, z), box(w, h, d, wHalf, y, z)];
}

function mirrorPair(wHalf, y, z) {
  return [box(0.16, 0.1, 0.14, -wHalf, y, z), box(0.16, 0.1, 0.14, wHalf, y, z)];
}

const MAT = {
  bodyWhite: { color: [0.96, 0.98, 1.0, 1], metalness: 0.42, roughness: 0.24 },
  glass: { color: [0.06, 0.11, 0.17, 1], metalness: 0.85, roughness: 0.1 },
  tire: { color: [0.08, 0.09, 0.11, 1], metalness: 0.08, roughness: 0.82 },
  rim: { color: [0.76, 0.81, 0.86, 1], metalness: 0.82, roughness: 0.24 },
  trimDark: { color: [0.13, 0.16, 0.2, 1], metalness: 0.3, roughness: 0.55 },
  headlight: { color: [1, 0.98, 0.9, 1], emissive: [1, 0.96, 0.82], roughness: 0.15 },
  taillight: { color: [1, 0.14, 0.2, 1], emissive: [1, 0.1, 0.16], roughness: 0.18 },
  busBlue: { color: [0.09, 0.46, 0.86, 1], metalness: 0.32, roughness: 0.3 },
  ambWhite: { color: [0.92, 0.94, 0.97, 1], metalness: 0.24, roughness: 0.30 },
  redStripe: { color: [0.94, 0.13, 0.18, 1], metalness: 0.22, roughness: 0.32 },
  amberStripe: { color: [0.99, 0.75, 0.12, 1], metalness: 0.2, roughness: 0.34 },
  policeNavy: { color: [0.1, 0.17, 0.3, 1], metalness: 0.38, roughness: 0.28 },
  fireRed: { color: [0.88, 0.11, 0.14, 1], metalness: 0.34, roughness: 0.28 },
  metalSilver: { color: [0.75, 0.8, 0.86, 1], metalness: 0.8, roughness: 0.26 },
  militaryOlive: { color: [0.24, 0.34, 0.2, 1], metalness: 0.14, roughness: 0.65 },
  beaconRed: { color: [1, 0.16, 0.22, 1], emissive: [1, 0.12, 0.18], roughness: 0.12 },
  beaconBlue: { color: [0.14, 0.7, 1, 1], emissive: [0.1, 0.65, 1], roughness: 0.12 },
  routeLed: { color: [0.2, 0.96, 0.82, 1], emissive: [0.15, 0.92, 0.78], roughness: 0.15 },
  riderSuit: { color: [0.18, 0.24, 0.31, 1], metalness: 0.08, roughness: 0.7 },
};

// ---------------------------------------------------------------------------
// 1. Sculpted Modern Sedan (4.5m x 1.8m x 1.44m)
// ---------------------------------------------------------------------------
function buildCar() {
  const L = 4.5, W = 1.82;
  // Lower sculpted body with tapered nose, rear deck, and beltline bevel
  const bodyLower = loftSections([
    { z: -L, y0: 0.24, y1: 0.74, w0: 1.56, w1: 1.48 },
    { z: -L + 0.25, y0: 0.20, y1: 0.90, w0: W, w1: W - 0.10 },
    { z: -1.35, y0: 0.20, y1: 0.94, w0: W, w1: W - 0.10 },
    { z: -0.24, y0: 0.22, y1: 0.74, w0: W - 0.08, w1: W - 0.18 },
    { z: 0.0, y0: 0.24, y1: 0.56, w0: 1.52, w1: 1.42 },
  ]);

  // Tapered upper cabin roof cap
  const cabinRoof = loftSections([
    { z: -L + 1.15, y0: 1.38, y1: 1.44, w0: 1.38, w1: 1.30 },
    { z: -L + 2.55, y0: 1.38, y1: 1.44, w0: 1.38, w1: 1.30 },
  ]);

  // Continuous sloped wrap-around greenhouse glass
  const glass = loftSections([
    { z: -L + 0.48, y0: 0.91, y1: 0.95, w0: 1.54, w1: 1.50 },
    { z: -L + 1.16, y0: 0.92, y1: 1.39, w0: 1.66, w1: 1.35 },
    { z: -L + 2.54, y0: 0.92, y1: 1.39, w0: 1.66, w1: 1.35 },
    { z: -1.16, y0: 0.90, y1: 0.95, w0: 1.62, w1: 1.56 },
  ]);

  const trim = merge([
    box(1.48, 0.16, 0.10, 0, 0.26, -0.02),
    box(1.05, 0.18, 0.05, 0, 0.45, -0.01),
    box(1.52, 0.16, 0.10, 0, 0.26, -L + 0.04),
    ...mirrorPair(0.92, 0.94, -1.32),
  ]);

  const wF = wheelPair(-0.84, W * 0.5, 0.32, 0.22);
  const wR = wheelPair(-L + 0.88, W * 0.5, 0.32, 0.22);

  return [
    { name: 'body', geometry: merge([bodyLower, cabinRoof]), material: MAT.bodyWhite },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'trim', geometry: trim, material: MAT.trimDark },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.60, 0.58, -0.02, 0.32, 0.11)), material: MAT.headlight },
    { name: 'taillight', geometry: merge([box(1.38, 0.09, 0.05, 0, 0.78, -L + 0.02)]), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 2. Vietnamese Scooter + Rider (1.92m x 0.72m x 1.44m)
// ---------------------------------------------------------------------------
function buildMotorbike() {
  const L = 1.92;
  const frontShield = loftSections([
    { z: -0.62, y0: 0.30, y1: 0.96, w0: 0.34, w1: 0.38 },
    { z: -0.34, y0: 0.32, y1: 1.00, w0: 0.38, w1: 0.32 },
    { z: -0.18, y0: 0.38, y1: 0.80, w0: 0.26, w1: 0.20 },
  ]);
  const floorAndTail = loftSections([
    { z: -L + 0.18, y0: 0.52, y1: 0.76, w0: 0.28, w1: 0.24 },
    { z: -1.15, y0: 0.34, y1: 0.74, w0: 0.38, w1: 0.34 },
    { z: -0.60, y0: 0.28, y1: 0.42, w0: 0.36, w1: 0.34 },
  ]);
  const seat = loftSections([
    { z: -L + 0.28, y0: 0.74, y1: 0.82, w0: 0.26, w1: 0.22 },
    { z: -0.82, y0: 0.72, y1: 0.80, w0: 0.28, w1: 0.24 },
  ]);
  const bar = box(0.68, 0.06, 0.07, 0, 1.04, -0.38);

  // Stylized rider with jacket, arms, and helmet
  const torso = new THREE.BoxGeometry(0.40, 0.52, 0.24);
  torso.rotateX(0.26);
  torso.translate(0, 1.08, -1.04);

  const armL = new THREE.BoxGeometry(0.10, 0.44, 0.10);
  armL.rotateX(0.88);
  armL.translate(-0.22, 1.10, -0.72);
  const armR = new THREE.BoxGeometry(0.10, 0.44, 0.10);
  armR.rotateX(0.88);
  armR.translate(0.22, 1.10, -0.72);

  const legL = box(0.12, 0.44, 0.14, -0.15, 0.58, -0.80);
  const legR = box(0.12, 0.44, 0.14, 0.15, 0.58, -0.80);

  const helmet = new THREE.SphereGeometry(0.16, 12, 8);
  helmet.translate(0, 1.46, -0.94);

  const visor = box(0.22, 0.09, 0.08, 0, 1.45, -0.80);

  const wF = singleWheel(-0.28, 0.25, 0.10);
  const wR = singleWheel(-L + 0.34, 0.25, 0.12);

  return [
    { name: 'body', geometry: merge([frontShield, floorAndTail, bar]), material: MAT.bodyWhite },
    { name: 'trim', geometry: seat, material: MAT.trimDark },
    { name: 'rider', geometry: merge([torso, armL, armR, legL, legR, helmet]), material: MAT.riderSuit },
    { name: 'glass', geometry: visor, material: MAT.glass },
    { name: 'tire', geometry: merge([wF.tire, wR.tire]), material: MAT.tire },
    { name: 'rim', geometry: merge([wF.rim, wR.rim]), material: MAT.rim },
    { name: 'headlight', geometry: box(0.18, 0.11, 0.06, 0, 0.84, -0.20), material: MAT.headlight },
    { name: 'taillight', geometry: box(0.18, 0.08, 0.05, 0, 0.72, -L + 0.18), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 3. Modern HCMC City Bus (10.8m x 2.5m x 3.16m)
// ---------------------------------------------------------------------------
function buildBus() {
  const L = 10.8, W = 2.5;
  const lower = loftSections([
    { z: -L + 0.04, y0: 0.34, y1: 1.44, w0: W - 0.10, w1: W },
    { z: -L + 0.30, y0: 0.32, y1: 1.46, w0: W, w1: W },
    { z: -0.25, y0: 0.32, y1: 1.46, w0: W, w1: W },
    { z: 0.0, y0: 0.36, y1: 1.40, w0: W - 0.14, w1: W - 0.10 },
  ]);
  const upper = loftSections([
    { z: -L + 0.08, y0: 1.44, y1: 2.94, w0: W, w1: W - 0.14 },
    { z: -L + 0.30, y0: 1.46, y1: 2.98, w0: W, w1: W - 0.12 },
    { z: -0.25, y0: 1.46, y1: 2.98, w0: W, w1: W - 0.12 },
    { z: -0.02, y0: 1.40, y1: 2.84, w0: W - 0.10, w1: W - 0.24 },
  ]);
  const glass = loftSections([
    { z: -L + 0.24, y0: 1.50, y1: 2.58, w0: W + 0.02, w1: W - 0.05 },
    { z: -0.06, y0: 1.48, y1: 2.60, w0: W + 0.02, w1: W - 0.08 },
  ]);
  const acPods = merge([
    box(1.52, 0.22, 2.2, 0, 3.08, -3.4),
    box(1.52, 0.22, 2.2, 0, 3.08, -7.4),
  ]);
  const routeLed = box(1.36, 0.14, 0.06, 0, 2.74, -0.06);
  const wF = wheelPair(-2.0, W * 0.5, 0.46, 0.3);
  const wR = wheelPair(-L + 2.45, W * 0.5, 0.46, 0.3);

  return [
    { name: 'bus_blue', geometry: lower, material: MAT.busBlue },
    { name: 'bus_white', geometry: merge([upper, acPods]), material: MAT.ambWhite },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'route_led', geometry: routeLed, material: MAT.routeLed },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.92, 0.68, -0.02, 0.36, 0.16)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.96, 0.86, -L + 0.04, 0.26, 0.32)), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 4. Delivery Van / Light Truck (5.9m x 2.0m x 2.4m)
// ---------------------------------------------------------------------------
function buildVanTruck() {
  const L = 5.9, W = 2.0;
  const cab = loftSections([
    { z: -1.80, y0: 0.32, y1: 2.18, w0: W - 0.10, w1: W - 0.18 },
    { z: -0.62, y0: 0.32, y1: 2.16, w0: W - 0.10, w1: W - 0.22 },
    { z: -0.14, y0: 0.32, y1: 1.24, w0: W - 0.12, w1: W - 0.20 },
    { z: 0.0, y0: 0.34, y1: 1.08, w0: W - 0.24, w1: W - 0.28 },
  ]);
  const cargo = loftSections([
    { z: -L, y0: 0.48, y1: 2.38, w0: W, w1: W - 0.06 },
    { z: -1.84, y0: 0.48, y1: 2.38, w0: W, w1: W - 0.06 },
  ]);
  const glass = loftSections([
    { z: -1.30, y0: 1.28, y1: 2.02, w0: W - 0.06, w1: W - 0.16 },
    { z: -0.64, y0: 1.28, y1: 2.02, w0: W - 0.06, w1: W - 0.18 },
    { z: -0.16, y0: 1.26, y1: 1.28, w0: W - 0.14, w1: W - 0.16 },
  ]);
  const wF = wheelPair(-0.96, W * 0.5, 0.36, 0.24);
  const wR = wheelPair(-L + 1.2, W * 0.5, 0.36, 0.24);

  return [
    { name: 'body', geometry: merge([cab, cargo]), material: MAT.bodyWhite },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'trim', geometry: merge([box(W - 0.18, 0.18, 0.14, 0, 0.32, -0.04), ...mirrorPair(W * 0.5 + 0.04, 1.48, -0.58)]), material: MAT.trimDark },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.72, 0.70, -0.02, 0.28, 0.14)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.78, 0.58, -L + 0.02, 0.28, 0.14)), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 5. Hero Emergency Ambulance (5.6m x 2.08m x 2.52m)
// ---------------------------------------------------------------------------
function buildAmbulance() {
  const L = 5.6, W = 2.08;
  const cab = loftSections([
    { z: -1.85, y0: 0.32, y1: 2.20, w0: W - 0.10, w1: W - 0.22 },
    { z: -0.78, y0: 0.32, y1: 2.16, w0: W - 0.10, w1: W - 0.26 },
    { z: -0.22, y0: 0.32, y1: 1.18, w0: W - 0.14, w1: W - 0.26 },
    { z: 0.0, y0: 0.34, y1: 0.96, w0: W - 0.28, w1: W - 0.34 },
  ]);
  const boxBody = loftSections([
    { z: -L, y0: 0.38, y1: 2.42, w0: W, w1: W - 0.10 },
    { z: -1.86, y0: 0.38, y1: 2.42, w0: W, w1: W - 0.10 },
  ]);
  const glass = loftSections([
    { z: -1.36, y0: 1.22, y1: 2.02, w0: W - 0.06, w1: W - 0.20 },
    { z: -0.78, y0: 1.22, y1: 2.02, w0: W - 0.06, w1: W - 0.22 },
    { z: -0.24, y0: 1.18, y1: 1.22, w0: W - 0.18, w1: W - 0.20 },
  ]);
  const rearWindows = merge([
    box(0.58, 0.44, 0.04, -0.45, 1.84, -L - 0.004),
    box(0.58, 0.44, 0.04, 0.45, 1.84, -L - 0.004),
  ]);
  const chev = (x, y, rotZ) => {
    const g = new THREE.BoxGeometry(0.18, 0.56, 0.036);
    g.rotateZ(rotZ);
    g.translate(x, y, -L - 0.004);
    return g;
  };
  const stripeRed = merge([
    box(W + 0.01, 0.22, L - 1.98, 0, 1.18, -(1.90 + (L - 1.98) * 0.5)),
    chev(-0.66, 0.98, -0.55),
    chev(-0.24, 0.98, -0.55),
    chev(0.24, 0.98, 0.55),
    chev(0.66, 0.98, 0.55),
  ]);
  const stripeAmber = merge([
    chev(-0.45, 0.98, -0.55),
    chev(0.45, 0.98, 0.55),
    box(W + 0.02, 0.07, L - 2.0, 0, 1.00, -(1.90 + (L - 2.0) * 0.5)),
  ]);
  const roofCross = merge([
    box(0.96, 0.04, 0.32, 0, 2.44, -3.75),
    box(0.32, 0.04, 0.96, 0, 2.44, -3.75),
  ]);
  const barHousing = box(1.36, 0.12, 0.28, 0, 2.46, -2.02);
  const beaconRed = merge([
    box(0.46, 0.14, 0.24, -0.40, 2.49, -2.02),
    box(0.26, 0.14, 0.14, -0.68, 2.38, -L + 0.12),
  ]);
  const beaconBlue = merge([
    box(0.46, 0.14, 0.24, 0.40, 2.49, -2.02),
    box(0.26, 0.14, 0.14, 0.68, 2.38, -L + 0.12),
  ]);

  const wF = wheelPair(-0.98, W * 0.5, 0.35, 0.24);
  const wR = wheelPair(-L + 1.15, W * 0.5, 0.35, 0.24);

  return [
    { name: 'body', geometry: merge([cab, boxBody]), material: MAT.ambWhite },
    { name: 'glass', geometry: merge([glass, rearWindows]), material: MAT.glass },
    { name: 'trim', geometry: merge([barHousing, box(1.5, 0.18, 0.12, 0, 0.32, -0.04), ...mirrorPair(W * 0.5 + 0.04, 1.42, -0.72)]), material: MAT.trimDark },
    { name: 'stripe_red', geometry: stripeRed, material: MAT.redStripe },
    { name: 'stripe_amber', geometry: stripeAmber, material: MAT.amberStripe },
    { name: 'cross_blue', geometry: roofCross, material: MAT.busBlue },
    { name: 'beacon_red', geometry: beaconRed, material: MAT.beaconRed },
    { name: 'beacon_blue', geometry: beaconBlue, material: MAT.beaconBlue },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.72, 0.68, -0.02, 0.28, 0.14)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.80, 0.74, -L + 0.02, 0.24, 0.20)), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 6. Fire Engine (8.0m x 2.36m x 2.95m)
// ---------------------------------------------------------------------------
function buildFireTruck() {
  const L = 8.0, W = 2.36;
  const cab = loftSections([
    { z: -2.38, y0: 0.38, y1: 2.58, w0: W - 0.08, w1: W - 0.16 },
    { z: -0.45, y0: 0.38, y1: 2.56, w0: W - 0.08, w1: W - 0.20 },
    { z: -0.08, y0: 0.38, y1: 1.48, w0: W - 0.10, w1: W - 0.18 },
    { z: 0.0, y0: 0.40, y1: 1.32, w0: W - 0.24, w1: W - 0.28 },
  ]);
  const body = loftSections([
    { z: -L, y0: 0.42, y1: 2.54, w0: W, w1: W - 0.08 },
    { z: -2.42, y0: 0.42, y1: 2.54, w0: W, w1: W - 0.08 },
  ]);
  const glass = loftSections([
    { z: -1.78, y0: 1.48, y1: 2.36, w0: W - 0.04, w1: W - 0.14 },
    { z: -0.46, y0: 1.48, y1: 2.36, w0: W - 0.04, w1: W - 0.16 },
    { z: -0.10, y0: 1.46, y1: 1.48, w0: W - 0.14, w1: W - 0.16 },
  ]);
  const shutters = box(W + 0.02, 1.24, L - 3.05, 0, 1.26, -(2.65 + (L - 3.05) * 0.5));
  const ladder = merge([
    box(0.11, 0.14, L - 2.65, -0.38, 2.64, -(2.5 + (L - 2.65) * 0.5)),
    box(0.11, 0.14, L - 2.65, 0.38, 2.64, -(2.5 + (L - 2.65) * 0.5)),
  ]);
  const stripeWhite = box(W + 0.02, 0.18, L - 0.35, 0, 0.90, -L * 0.5);
  const beaconRed = box(0.65, 0.16, 0.26, -0.45, 2.66, -0.9);
  const beaconBlue = box(0.65, 0.16, 0.26, 0.45, 2.66, -0.9);

  const wF = wheelPair(-1.25, W * 0.5, 0.44, 0.28);
  const wR = wheelPair(-L + 1.65, W * 0.5, 0.44, 0.28);

  return [
    { name: 'body', geometry: merge([cab, body]), material: MAT.fireRed },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'metal', geometry: merge([shutters, ladder]), material: MAT.metalSilver },
    { name: 'stripe_white', geometry: stripeWhite, material: MAT.ambWhite },
    { name: 'beacon_red', geometry: beaconRed, material: MAT.beaconRed },
    { name: 'beacon_blue', geometry: beaconBlue, material: MAT.beaconBlue },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.84, 0.78, -0.02, 0.34, 0.16)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.88, 0.78, -L + 0.02, 0.28, 0.18)), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 7. Police Patrol SUV (4.9m x 1.92m x 1.78m)
// ---------------------------------------------------------------------------
function buildPolice() {
  const L = 4.9, W = 1.92;
  const bodyLower = loftSections([
    { z: -L, y0: 0.28, y1: 1.04, w0: 1.72, w1: 1.64 },
    { z: -L + 0.25, y0: 0.24, y1: 1.06, w0: W, w1: W - 0.10 },
    { z: -1.25, y0: 0.24, y1: 1.06, w0: W, w1: W - 0.10 },
    { z: -0.22, y0: 0.26, y1: 0.86, w0: W - 0.08, w1: W - 0.18 },
    { z: 0.0, y0: 0.28, y1: 0.68, w0: 1.64, w1: 1.54 },
  ]);
  const roof = loftSections([
    { z: -L + 0.45, y0: 1.60, y1: 1.66, w0: 1.44, w1: 1.36 },
    { z: -L + 2.95, y0: 1.60, y1: 1.66, w0: 1.44, w1: 1.36 },
  ]);
  const glass = loftSections([
    { z: -L + 0.26, y0: 1.04, y1: 1.61, w0: 1.74, w1: 1.40 },
    { z: -L + 2.95, y0: 1.04, y1: 1.61, w0: 1.74, w1: 1.40 },
    { z: -1.16, y0: 1.02, y1: 1.06, w0: 1.72, w1: 1.66 },
  ]);
  const doorWhite = box(W + 0.01, 0.64, 1.95, 0, 0.72, -2.55);
  const beaconRed = box(0.45, 0.13, 0.22, -0.32, 1.72, -2.35);
  const beaconBlue = box(0.45, 0.13, 0.22, 0.32, 1.72, -2.35);

  const wF = wheelPair(-0.9, W * 0.5, 0.34, 0.23);
  const wR = wheelPair(-L + 0.92, W * 0.5, 0.34, 0.23);

  return [
    { name: 'body', geometry: merge([bodyLower, roof]), material: MAT.policeNavy },
    { name: 'door_white', geometry: doorWhite, material: MAT.ambWhite },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'trim', geometry: merge(mirrorPair(0.98, 1.06, -1.30)), material: MAT.trimDark },
    { name: 'beacon_red', geometry: beaconRed, material: MAT.beaconRed },
    { name: 'beacon_blue', geometry: beaconBlue, material: MAT.beaconBlue },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.66, 0.68, -0.02, 0.28, 0.14)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.68, 0.88, -L + 0.02, 0.30, 0.14)), material: MAT.taillight },
  ];
}

// ---------------------------------------------------------------------------
// 8. Military Tactical Truck (6.0m x 2.1m x 2.45m)
// ---------------------------------------------------------------------------
function buildMilitary() {
  const L = 6.0, W = 2.1;
  const cab = loftSections([
    { z: -2.15, y0: 0.40, y1: 2.22, w0: W - 0.10, w1: W - 0.22 },
    { z: -1.00, y0: 0.40, y1: 2.20, w0: W - 0.10, w1: W - 0.22 },
    { z: -0.58, y0: 0.40, y1: 1.48, w0: W - 0.12, w1: W - 0.20 },
    { z: 0.0, y0: 0.42, y1: 1.32, w0: W - 0.22, w1: W - 0.28 },
  ]);
  const canopy = loftSections([
    { z: -L, y0: 0.56, y1: 2.38, w0: W, w1: W - 0.26 },
    { z: -2.22, y0: 0.56, y1: 2.38, w0: W, w1: W - 0.26 },
  ]);
  const glass = loftSections([
    { z: -1.30, y0: 1.50, y1: 2.08, w0: W - 0.08, w1: W - 0.20 },
    { z: -0.98, y0: 1.50, y1: 2.08, w0: W - 0.08, w1: W - 0.20 },
    { z: -0.60, y0: 1.48, y1: 1.50, w0: W - 0.16, w1: W - 0.18 },
  ]);
  const beaconRed = box(0.36, 0.13, 0.2, -0.32, 2.28, -1.55);
  const beaconBlue = box(0.36, 0.13, 0.2, 0.32, 2.28, -1.55);

  const wF = wheelPair(-1.05, W * 0.5, 0.42, 0.28);
  const wR = wheelPair(-L + 1.25, W * 0.5, 0.42, 0.28);

  return [
    { name: 'body', geometry: merge([cab, canopy]), material: MAT.militaryOlive },
    { name: 'glass', geometry: glass, material: MAT.glass },
    { name: 'beacon_red', geometry: beaconRed, material: MAT.amberStripe },
    { name: 'beacon_blue', geometry: beaconBlue, material: MAT.beaconRed },
    { name: 'tire', geometry: merge([...wF.tires, ...wR.tires]), material: MAT.tire },
    { name: 'rim', geometry: merge([...wF.rims, ...wR.rims]), material: MAT.rim },
    { name: 'headlight', geometry: merge(lightPair(0.72, 0.92, -0.02, 0.24, 0.14)), material: MAT.headlight },
    { name: 'taillight', geometry: merge(lightPair(0.76, 0.72, -L + 0.02, 0.24, 0.14)), material: MAT.taillight },
  ];
}

const MODELS = {
  car: buildCar,
  motorbike: buildMotorbike,
  bus: buildBus,
  van_truck: buildVanTruck,
  ev_ambulance: buildAmbulance,
  ev_fire: buildFireTruck,
  ev_police: buildPolice,
  ev_military: buildMilitary,
};

for (const [name, builder] of Object.entries(MODELS)) {
  const parts = builder();
  const glb = packGLB(parts);
  const outPath = path.join(OUT_DIR, `${name}.glb`);
  fs.writeFileSync(outPath, glb);
  const tris = parts.reduce((acc, p) => acc + p.geometry.getAttribute('position').count / 3, 0);
  console.log(`Generated ${name}.glb -> ${(glb.byteLength / 1024).toFixed(1)} KB (${Math.round(tris)} tris)`);
}
