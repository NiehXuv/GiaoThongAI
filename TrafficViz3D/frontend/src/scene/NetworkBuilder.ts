import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import type { NetworkData, Point2D } from '../types';

function safeMerge(geos: THREE.BufferGeometry[], keepUv = false): THREE.BufferGeometry | null {
  if (!geos.length) return null;
  const cleaned = geos.map((g) => {
    const nonIdx = g.index ? g.toNonIndexed() : g;
    if (!nonIdx.getAttribute('normal')) nonIdx.computeVertexNormals();
    if (!keepUv && nonIdx.getAttribute('uv')) nonIdx.deleteAttribute('uv');
    return nonIdx;
  });
  return mergeGeometries(cleaned, false);
}

function assignPlanarUVs(geo: THREE.BufferGeometry, scale = 16): THREE.BufferGeometry {
  const pos = geo.getAttribute('position');
  const uvs = new Float32Array(pos.count * 2);
  for (let i = 0; i < pos.count; i++) {
    uvs[i * 2] = pos.getX(i) / scale;
    uvs[i * 2 + 1] = pos.getZ(i) / scale;
  }
  geo.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
  return geo;
}

/** Build a flat ribbon on the XZ plane at height `y` with given `width` along a 2D polyline. */
export function buildRibbonGeometry(
  pts: Point2D[],
  width: number,
  y: number,
  offsetLeft = 0
): THREE.BufferGeometry | null {
  if (pts.length < 2) return null;
  const half = width * 0.5;
  const positions: number[] = [];
  const normals: number[] = [];
  const indices: number[] = [];

  const leftPts: Point2D[] = [];
  const rightPts: Point2D[] = [];

  for (let i = 0; i < pts.length; i++) {
    let dx = 0;
    let dz = 0;
    if (i === 0) {
      dx = pts[1][0] - pts[0][0];
      dz = pts[1][1] - pts[0][1];
    } else if (i === pts.length - 1) {
      dx = pts[i][0] - pts[i - 1][0];
      dz = pts[i][1] - pts[i - 1][1];
    } else {
      const dx1 = pts[i][0] - pts[i - 1][0];
      const dz1 = pts[i][1] - pts[i - 1][1];
      const l1 = Math.hypot(dx1, dz1) || 1;
      const dx2 = pts[i + 1][0] - pts[i][0];
      const dz2 = pts[i + 1][1] - pts[i][1];
      const l2 = Math.hypot(dx2, dz2) || 1;
      dx = dx1 / l1 + dx2 / l2;
      dz = dz1 / l1 + dz2 / l2;
    }
    const len = Math.hypot(dx, dz) || 1;
    const nx = dz / len;
    const nz = -dx / len;
    const cx = pts[i][0] + nx * offsetLeft;
    const cz = pts[i][1] + nz * offsetLeft;
    leftPts.push([cx + nx * half, cz + nz * half]);
    rightPts.push([cx - nx * half, cz - nz * half]);
  }

  for (let i = 0; i < pts.length; i++) {
    positions.push(leftPts[i][0], y, leftPts[i][1]);
    positions.push(rightPts[i][0], y, rightPts[i][1]);
    normals.push(0, 1, 0, 0, 1, 0);
  }
  for (let i = 0; i < pts.length - 1; i++) {
    const a = i * 2;
    const b = a + 1;
    const c = a + 2;
    const d = a + 3;
    indices.push(a, b, c, b, d, c);
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setIndex(indices);
  return geo;
}

function buildExpandedPolygonGeo(poly: Point2D[], center: Point2D, expandM: number, y: number): THREE.BufferGeometry | null {
  if (poly.length < 3) return null;
  const shape = new THREE.Shape();
  for (let i = 0; i < poly.length; i++) {
    const dx = poly[i][0] - center[0];
    const dz = poly[i][1] - center[1];
    const r = Math.hypot(dx, dz) || 1;
    const px = poly[i][0] + (dx / r) * expandM;
    const pz = poly[i][1] + (dz / r) * expandM;
    if (i === 0) shape.moveTo(px, -pz);
    else shape.lineTo(px, -pz);
  }
  shape.closePath();
  const geo = new THREE.ShapeGeometry(shape);
  geo.rotateX(-Math.PI * 0.5);
  geo.translate(0, y, 0);
  return geo;
}

function buildQuad(
  cx: number,
  cz: number,
  dirX: number,
  dirZ: number,
  length: number,
  width: number,
  y: number
): THREE.BufferGeometry {
  const nx = dirZ;
  const nz = -dirX;
  const hl = length * 0.5;
  const hw = width * 0.5;
  const verts = new Float32Array([
    cx - dirX * hl + nx * hw, y, cz - dirZ * hl + nz * hw,
    cx - dirX * hl - nx * hw, y, cz - dirZ * hl - nz * hw,
    cx + dirX * hl + nx * hw, y, cz + dirZ * hl + nz * hw,
    cx + dirX * hl - nx * hw, y, cz + dirZ * hl - nz * hw,
  ]);
  const norms = new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0]);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(verts, 3));
  geo.setAttribute('normal', new THREE.BufferAttribute(norms, 3));
  geo.setIndex([0, 1, 2, 1, 3, 2]);
  return geo;
}

function buildArrowGeo(
  cx: number,
  cz: number,
  dirX: number,
  dirZ: number,
  dirs: string[],
  y: number
): THREE.BufferGeometry[] {
  const out: THREE.BufferGeometry[] = [];
  out.push(buildQuad(cx - dirX * 0.6, cz - dirZ * 0.6, dirX, dirZ, 2.1, 0.22, y));

  const nx = dirZ;
  const nz = -dirX;
  const tipX = cx + dirX * 1.1;
  const tipZ = cz + dirZ * 1.1;

  if (dirs.includes('s') || dirs.length === 0) {
    const verts = new Float32Array([
      tipX, y, tipZ,
      cx + dirX * 0.35 + nx * 0.55, y, cz + dirZ * 0.35 + nz * 0.55,
      cx + dirX * 0.35 - nx * 0.55, y, cz + dirZ * 0.35 - nz * 0.55,
    ]);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(verts, 3));
    g.setAttribute('normal', new THREE.Float32BufferAttribute([0, 1, 0, 0, 1, 0, 0, 1, 0], 3));
    out.push(g);
  }
  if (dirs.includes('l')) {
    out.push(buildQuad(cx + dirX * 0.1 + nx * 0.48, cz + dirZ * 0.1 + nz * 0.48, nx, nz, 0.9, 0.2, y));
  }
  if (dirs.includes('r')) {
    out.push(buildQuad(cx + dirX * 0.1 - nx * 0.48, cz + dirZ * 0.1 - nz * 0.48, -nx, -nz, 0.9, 0.2, y));
  }
  return out;
}

function polyLen(pts: Point2D[]): number {
  let tot = 0;
  for (let i = 1; i < pts.length; i++) {
    tot += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  }
  return tot;
}

function samplePointAndDir(pts: Point2D[], distFromStart: number): { x: number; z: number; dx: number; dz: number } | null {
  let acc = 0;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1];
    const b = pts[i];
    const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (seg < 1e-4) continue;
    if (acc + seg >= distFromStart) {
      const t = Math.max(0, Math.min(1, (distFromStart - acc) / seg));
      return {
        x: a[0] + (b[0] - a[0]) * t,
        z: a[1] + (b[1] - a[1]) * t,
        dx: (b[0] - a[0]) / seg,
        dz: (b[1] - a[1]) / seg,
      };
    }
    acc += seg;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Deep wet-charcoal asphalt & concrete paving textures (clean, no dark blotches)
// ---------------------------------------------------------------------------
function createAsphaltTextures(): { map: THREE.CanvasTexture; roughnessMap: THREE.CanvasTexture } {
  const size = 512;
  const cCol = document.createElement('canvas');
  cCol.width = size;
  cCol.height = size;
  const ctxC = cCol.getContext('2d')!;

  const cRough = document.createElement('canvas');
  cRough.width = size;
  cRough.height = size;
  const ctxR = cRough.getContext('2d')!;

  ctxC.fillStyle = '#343e49';
  ctxC.fillRect(0, 0, size, size);

  ctxR.fillStyle = '#8e8e8e';
  ctxR.fillRect(0, 0, size, size);

  let seed = 1337;
  const rnd = () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };

  // Gentle organic roughness sheen variation only
  for (let i = 0; i < 36; i++) {
    const x = rnd() * size;
    const y = rnd() * size;
    const r = 34 + rnd() * 72;
    const gloss = rnd() > 0.45;
    const gR = ctxR.createRadialGradient(x, y, 4, x, y, r);
    gR.addColorStop(0, gloss ? 'rgba(98,98,98,0.36)' : 'rgba(165,165,165,0.25)');
    gR.addColorStop(1, 'rgba(140,140,140,0)');
    ctxR.fillStyle = gR;
    ctxR.fillRect(x - r, y - r, r * 2, r * 2);
  }

  // Uniform fine mineral aggregate grain
  for (let i = 0; i < 7500; i++) {
    const x = Math.floor(rnd() * size);
    const y = Math.floor(rnd() * size);
    const v = Math.floor(44 + rnd() * 16);
    ctxC.fillStyle = `rgb(${v},${v + 8},${v + 16})`;
    ctxC.fillRect(x, y, 2, 2);
  }

  const map = new THREE.CanvasTexture(cCol);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 4;

  const roughnessMap = new THREE.CanvasTexture(cRough);
  roughnessMap.wrapS = roughnessMap.wrapT = THREE.RepeatWrapping;
  roughnessMap.anisotropy = 4;

  return { map, roughnessMap };
}

function createSidewalkTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext('2d')!;
  ctx.fillStyle = '#74808c';
  ctx.fillRect(0, 0, 256, 256);

  ctx.strokeStyle = 'rgba(40, 48, 58, 0.42)';
  ctx.lineWidth = 2;
  for (let p = 0; p <= 256; p += 64) {
    ctx.beginPath();
    ctx.moveTo(p, 0);
    ctx.lineTo(p, 256);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, p);
    ctx.lineTo(256, p);
    ctx.stroke();
  }

  let seed = 4242;
  const rnd = () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
  for (let i = 0; i < 1200; i++) {
    const v = Math.floor(104 + rnd() * 22);
    ctx.fillStyle = `rgba(${v},${v + 8},${v + 16},0.22)`;
    ctx.fillRect(Math.floor(rnd() * 256), Math.floor(rnd() * 256), 2, 2);
  }

  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

function trimPolylineBothEnds(pts: Point2D[], trimStart: number, trimEnd: number): Point2D[] {
  const len = polyLen(pts);
  if (len <= trimStart + trimEnd + 3.0) return [];
  const out: Point2D[] = [];
  let acc = 0;
  const lo = trimStart;
  const hi = len - trimEnd;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1];
    const b = pts[i];
    const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (seg < 1e-4) continue;
    const s0 = acc;
    const s1 = acc + seg;
    if (s1 >= lo && s0 <= hi) {
      const t0 = Math.max(0, (lo - s0) / seg);
      const t1 = Math.min(1, (hi - s0) / seg);
      const p0: Point2D = [a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0];
      const p1: Point2D = [a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1];
      if (!out.length || Math.hypot(p0[0] - out[out.length - 1][0], p0[1] - out[out.length - 1][1]) > 0.05) {
        out.push(p0);
      }
      if (Math.hypot(p1[0] - out[out.length - 1][0], p1[1] - out[out.length - 1][1]) > 0.05) {
        out.push(p1);
      }
    }
    acc = s1;
  }
  return out.length >= 2 ? out : [];
}

/** 3D raised curb strip (top cap + inner & outer faces) outside carriageway edges. */
function buildRaisedCurbGeo(
  pts: Point2D[],
  width: number,
  y0: number,
  y1: number,
  offsetLeft: number
): THREE.BufferGeometry | null {
  if (pts.length < 2) return null;
  const half = width * 0.5;
  const leftPts: Point2D[] = [];
  const rightPts: Point2D[] = [];

  for (let i = 0; i < pts.length; i++) {
    let dx = 0;
    let dz = 0;
    if (i === 0) {
      dx = pts[1][0] - pts[0][0];
      dz = pts[1][1] - pts[0][1];
    } else if (i === pts.length - 1) {
      dx = pts[i][0] - pts[i - 1][0];
      dz = pts[i][1] - pts[i - 1][1];
    } else {
      const dx1 = pts[i][0] - pts[i - 1][0];
      const dz1 = pts[i][1] - pts[i - 1][1];
      const l1 = Math.hypot(dx1, dz1) || 1;
      const dx2 = pts[i + 1][0] - pts[i][0];
      const dz2 = pts[i + 1][1] - pts[i][1];
      const l2 = Math.hypot(dx2, dz2) || 1;
      dx = dx1 / l1 + dx2 / l2;
      dz = dz1 / l1 + dz2 / l2;
    }
    const len = Math.hypot(dx, dz) || 1;
    const nx = dz / len;
    const nz = -dx / len;
    const cx = pts[i][0] + nx * offsetLeft;
    const cz = pts[i][1] + nz * offsetLeft;
    leftPts.push([cx + nx * half, cz + nz * half]);
    rightPts.push([cx - nx * half, cz - nz * half]);
  }

  const pos: number[] = [];
  const pushTri = (a: [number, number, number], b: [number, number, number], c: [number, number, number]) => {
    pos.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]);
  };

  for (let i = 0; i < pts.length - 1; i++) {
    const la = leftPts[i];
    const lb = leftPts[i + 1];
    const ra = rightPts[i];
    const rb = rightPts[i + 1];

    // Top face
    pushTri([la[0], y1, la[1]], [ra[0], y1, ra[1]], [lb[0], y1, lb[1]]);
    pushTri([ra[0], y1, ra[1]], [rb[0], y1, rb[1]], [lb[0], y1, lb[1]]);
    // Left wall
    pushTri([la[0], y0, la[1]], [la[0], y1, la[1]], [lb[0], y0, lb[1]]);
    pushTri([la[0], y1, la[1]], [lb[0], y1, lb[1]], [lb[0], y0, lb[1]]);
    // Right wall
    pushTri([ra[0], y0, ra[1]], [rb[0], y0, rb[1]], [ra[0], y1, ra[1]]);
    pushTri([rb[0], y0, rb[1]], [rb[0], y1, rb[1]], [ra[0], y1, ra[1]]);
  }

  if (!pos.length) return null;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.computeVertexNormals();
  return geo;
}

export class NetworkBuilder {
  public readonly root = new THREE.Group();
  public readonly propsGroup = new THREE.Group();
  private groundMat!: THREE.ShaderMaterial;
  private lampBulbMat: THREE.MeshBasicMaterial | null = null;

  constructor(net: NetworkData) {
    this.buildTechGridGround(net);
    this.buildRoadsAndJunctions(net);
    this.buildStreetProps(net);
    this.root.add(this.propsGroup);
  }

  private buildTechGridGround(net: NetworkData): void {
    const size = Math.max(net.bounds.width, net.bounds.height) + 1800;
    const geo = new THREE.PlaneGeometry(size, size, 1, 1);
    geo.rotateX(-Math.PI * 0.5);

    const mat = new THREE.ShaderMaterial({
      uniforms: {
        uBase: { value: new THREE.Color(0x283544) },
        uGridMinor: { value: new THREE.Color(0x364657) },
        uGridMajor: { value: new THREE.Color(0x455a70) },
        uNodeDot: { value: new THREE.Color(0x2ce3bb) },
        uFogColor: { value: new THREE.Color(0x324150) },
      },
      vertexShader: /* glsl */ `
        varying vec3 vWorldPos;
        void main() {
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: /* glsl */ `
        uniform vec3 uBase;
        uniform vec3 uGridMinor;
        uniform vec3 uGridMajor;
        uniform vec3 uNodeDot;
        uniform vec3 uFogColor;
        varying vec3 vWorldPos;

        float gridLine(vec2 coord, float spacing, float thickness) {
          vec2 p = abs(fract(coord / spacing - 0.5) - 0.5) / fwidth(coord / spacing);
          float d = min(p.x, p.y);
          return 1.0 - min(d / thickness, 1.0);
        }

        void main() {
          vec2 xz = vWorldPos.xz;
          float minor = gridLine(xz, 10.0, 0.85);
          float major = gridLine(xz, 40.0, 1.15);

          vec2 cell = fract(xz / 40.0 + 0.5) - 0.5;
          float distToNode = length(cell * 40.0);
          float dotMask = smoothstep(0.32, 0.10, distToNode);

          vec3 col = uBase;
          col = mix(col, uGridMinor, minor * 0.65);
          col = mix(col, uGridMajor, major * 0.85);
          col = mix(col, uNodeDot, dotMask * 0.55);

          float dist = length(xz);
          float fade = smoothstep(580.0, 1380.0, dist);
          col = mix(col, uFogColor, fade);

          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });

    this.groundMat = mat;
    const ground = new THREE.Mesh(geo, mat);
    ground.position.y = -0.02;
    this.root.add(ground);
  }

  private buildRoadsAndJunctions(net: NetworkData): void {
    const sidewalkGeos: THREE.BufferGeometry[] = [];
    const curbGeos: THREE.BufferGeometry[] = [];
    const raisedCurbGeos: THREE.BufferGeometry[] = [];
    const asphaltGeos: THREE.BufferGeometry[] = [];
    const tireTrackGeos: THREE.BufferGeometry[] = [];
    const whiteMarkingGeos: THREE.BufferGeometry[] = [];
    const yellowMarkingGeos: THREE.BufferGeometry[] = [];

    const tlSet = new Set(net.trafficLights.map((t) => t.id));

    for (const edge of net.edges) {
      // Continuous concrete sidewalk apron beneath roadway (never clips road because y=0.008 < 0.024)
      const swGeo = buildRibbonGeometry(edge.center, edge.width + 5.2, 0.008);
      if (swGeo) {
        assignPlanarUVs(swGeo, 4);
        sidewalkGeos.push(swGeo);
      }

      // Crisp dark curb shadow line framing the road edge
      const curbGeo = buildRibbonGeometry(edge.center, edge.width + 0.66, 0.015);
      if (curbGeo) curbGeos.push(curbGeo);

      const roadGeo = buildRibbonGeometry(edge.center, edge.width + 0.42, 0.024);
      if (roadGeo) {
        assignPlanarUVs(roadGeo, 18);
        asphaltGeos.push(roadGeo);
      }

      // 3D raised concrete curbs trimmed away from intersections so corners never clip
      if (edge.length > 22) {
        const trimmed = trimPolylineBothEnds(edge.center, 6.5, 6.5);
        if (trimmed.length >= 2) {
          const curbOffset = edge.width * 0.5 + 0.36;
          const rcRight = buildRaisedCurbGeo(trimmed, 0.24, 0.01, 0.14, -curbOffset);
          if (rcRight) raisedCurbGeos.push(rcRight);
          if (!edge.opposite) {
            const rcLeft = buildRaisedCurbGeo(trimmed, 0.24, 0.01, 0.14, curbOffset);
            if (rcLeft) raisedCurbGeos.push(rcLeft);
          }
        }
      }

      // Subtle tire-wear tracks along each driving lane
      for (const lane of edge.lanes) {
        const track = buildRibbonGeometry(lane.shape, Math.max(0.7, lane.width * 0.46), 0.029);
        if (track) tireTrackGeos.push(track);
      }

      const len = polyLen(edge.center);

      // Dashed white lane dividers
      for (let li = 0; li < edge.lanes.length - 1; li++) {
        const laneA = edge.lanes[li];
        const laneB = edge.lanes[li + 1];
        const dividerPts: Point2D[] = [];
        const nPts = Math.min(laneA.shape.length, laneB.shape.length);
        for (let k = 0; k < nPts; k++) {
          dividerPts.push([
            (laneA.shape[k][0] + laneB.shape[k][0]) * 0.5,
            (laneA.shape[k][1] + laneB.shape[k][1]) * 0.5,
          ]);
        }
        const dLen = polyLen(dividerPts);
        for (let d = 5; d < dLen - 14; d += 8.8) {
          const s = samplePointAndDir(dividerPts, d);
          if (s) {
            whiteMarkingGeos.push(buildQuad(s.x, s.z, s.dx, s.dz, 3.8, 0.15, 0.042));
          }
        }
      }

      // Double yellow centerlines on two-way roads
      if (edge.opposite && edge.id < edge.opposite) {
        const halfW = edge.width * 0.5 + 0.15;
        const y1 = buildRibbonGeometry(edge.center, 0.14, 0.043, halfW + 0.15);
        const y2 = buildRibbonGeometry(edge.center, 0.14, 0.043, halfW - 0.15);
        if (y1) yellowMarkingGeos.push(y1);
        if (y2) yellowMarkingGeos.push(y2);
      }

      // Zebra crosswalks, stop bars, and directional arrows at signalized intersections
      if (tlSet.has(edge.to) && edge.length > 14) {
        const stopDist = Math.max(2, len - 0.8);
        const stopSample = samplePointAndDir(edge.center, stopDist);
        if (stopSample) {
          whiteMarkingGeos.push(
            buildQuad(stopSample.x, stopSample.z, stopSample.dx, stopSample.dz, 0.42, edge.width - 0.4, 0.042)
          );
          const zebraSample = samplePointAndDir(edge.center, Math.max(2, len - 3.8));
          if (zebraSample) {
            const nx = zebraSample.dz;
            const nz = -zebraSample.dx;
            const stripes = Math.max(4, Math.floor(edge.width / 0.92));
            for (let sIdx = 0; sIdx < stripes; sIdx++) {
              const offset = -edge.width * 0.5 + 0.55 + (sIdx / Math.max(1, stripes - 1)) * (edge.width - 1.1);
              whiteMarkingGeos.push(
                buildQuad(
                  zebraSample.x + nx * offset,
                  zebraSample.z + nz * offset,
                  zebraSample.dx,
                  zebraSample.dz,
                  2.9,
                  0.46,
                  0.042
                )
              );
            }
          }
        }

        if (edge.length > 20) {
          for (const lane of edge.lanes) {
            const lLen = polyLen(lane.shape);
            const aSample = samplePointAndDir(lane.shape, Math.max(3, lLen - 11.5));
            if (aSample) {
              whiteMarkingGeos.push(...buildArrowGeo(aSample.x, aSample.z, aSample.dx, aSample.dz, edge.dirs, 0.042));
            }
          }
        }
      }
    }

    // Junction asphalt pads + expanded corner-wrapping sidewalk & curb aprons
    for (const j of net.junctions) {
      if (j.shape.length < 3) continue;
      const swApron = buildExpandedPolygonGeo(j.shape, j.pos, 2.6, 0.006);
      if (swApron) {
        assignPlanarUVs(swApron, 4);
        sidewalkGeos.push(swApron);
      }

      const curbApron = buildExpandedPolygonGeo(j.shape, j.pos, 0.33, 0.014);
      if (curbApron) curbGeos.push(curbApron);

      const jGeo = buildExpandedPolygonGeo(j.shape, j.pos, 0.0, 0.028);
      if (jGeo) {
        assignPlanarUVs(jGeo, 18);
        asphaltGeos.push(jGeo);
      }
    }

    const mergedSw = safeMerge(sidewalkGeos, true);
    if (mergedSw) {
      const swTex = createSidewalkTexture();
      const mat = new THREE.MeshStandardMaterial({
        map: swTex,
        roughness: 0.82,
        metalness: 0.04,
        envMapIntensity: 0.65,
      });
      this.root.add(new THREE.Mesh(mergedSw, mat));
    }

    const mergedCurb = safeMerge(curbGeos);
    if (mergedCurb) {
      this.root.add(new THREE.Mesh(mergedCurb, new THREE.MeshBasicMaterial({ color: 0x242c35 })));
    }

    const mergedRaisedCurb = safeMerge(raisedCurbGeos);
    if (mergedRaisedCurb) {
      this.root.add(
        new THREE.Mesh(
          mergedRaisedCurb,
          new THREE.MeshStandardMaterial({
            color: 0x8d9aa8,
            roughness: 0.78,
            metalness: 0.05,
            side: THREE.DoubleSide,
          })
        )
      );
    }

    const mergedAsphalt = safeMerge(asphaltGeos, true);
    if (mergedAsphalt) {
      const { map, roughnessMap } = createAsphaltTextures();
      const mat = new THREE.MeshStandardMaterial({
        map,
        roughnessMap,
        roughness: 0.78,
        metalness: 0.10,
        envMapIntensity: 0.72,
      });
      this.root.add(new THREE.Mesh(mergedAsphalt, mat));
    }

    const mergedTracks = safeMerge(tireTrackGeos);
    if (mergedTracks) {
      this.root.add(
        new THREE.Mesh(
          mergedTracks,
          new THREE.MeshBasicMaterial({
            color: 0x1d252e,
            transparent: true,
            opacity: 0.24,
            depthWrite: false,
          })
        )
      );
    }

    const mergedWhite = safeMerge(whiteMarkingGeos);
    if (mergedWhite) {
      this.root.add(new THREE.Mesh(mergedWhite, new THREE.MeshBasicMaterial({ color: 0xe6edf5 })));
    }

    const mergedYellow = safeMerge(yellowMarkingGeos);
    if (mergedYellow) {
      this.root.add(new THREE.Mesh(mergedYellow, new THREE.MeshBasicMaterial({ color: 0xe2b430 })));
    }
  }

  private buildStreetProps(net: NetworkData): void {
    const lampTransforms: THREE.Matrix4[] = [];
    const treeTransforms: THREE.Matrix4[] = [];
    const dummy = new THREE.Object3D();

    const roadClearanceCheck = (x: number, z: number, minD: number): boolean => {
      for (const j of net.junctions) {
        if (Math.hypot(x - j.pos[0], z - j.pos[1]) < minD) return false;
      }
      return true;
    };

    for (const edge of net.edges) {
      if (edge.length < 44) continue;
      const len = polyLen(edge.center);
      const offsetRight = edge.width * 0.5 + 1.45;
      for (let d = 18; d < len - 18; d += 40) {
        const s = samplePointAndDir(edge.center, d);
        if (!s) continue;
        const lx = s.x - s.dz * offsetRight;
        const lz = s.z + s.dx * offsetRight;
        if (!roadClearanceCheck(lx, lz, 15)) continue;

        const yaw = Math.atan2(s.dz, -s.dx);
        dummy.position.set(lx, 0.01, lz);
        dummy.rotation.set(0, yaw, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        lampTransforms.push(dummy.matrix.clone());

        if (d % 80 === 18 && roadClearanceCheck(lx - s.dz * 1.4, lz + s.dx * 1.4, 17)) {
          dummy.position.set(lx - s.dz * 1.35, 0.01, lz + s.dx * 1.35);
          dummy.rotation.set(0, (d * 1.37) % Math.PI, 0);
          const sc = 0.85 + ((Math.abs(lx + lz) * 13) % 4) * 0.08;
          dummy.scale.set(sc, sc, sc);
          dummy.updateMatrix();
          treeTransforms.push(dummy.matrix.clone());
        }
      }
    }

    if (lampTransforms.length) {
      const poleGeo = new THREE.CylinderGeometry(0.08, 0.12, 6.2, 8);
      poleGeo.translate(0, 3.1, 0);
      const armGeo = new THREE.BoxGeometry(1.6, 0.08, 0.10);
      armGeo.translate(0.76, 6.15, 0);
      const headGeo = new THREE.BoxGeometry(0.55, 0.10, 0.24);
      headGeo.translate(1.42, 6.10, 0);
      const poleMerged = safeMerge([poleGeo, armGeo, headGeo])!;
      const poleInst = new THREE.InstancedMesh(
        poleMerged,
        new THREE.MeshStandardMaterial({ color: 0x6b7785, metalness: 0.65, roughness: 0.36 }),
        lampTransforms.length
      );

      const bulbGeo = new THREE.BoxGeometry(0.40, 0.05, 0.18);
      bulbGeo.translate(1.42, 6.04, 0);
      this.lampBulbMat = new THREE.MeshBasicMaterial({ color: 0xe2d5aa, toneMapped: false });
      const bulbInst = new THREE.InstancedMesh(
        bulbGeo,
        this.lampBulbMat,
        lampTransforms.length
      );

      lampTransforms.forEach((m, i) => {
        poleInst.setMatrixAt(i, m);
        bulbInst.setMatrixAt(i, m);
      });
      poleInst.instanceMatrix.needsUpdate = true;
      bulbInst.instanceMatrix.needsUpdate = true;
      this.propsGroup.add(poleInst, bulbInst);
    }

    if (treeTransforms.length) {
      const trunkGeo = new THREE.CylinderGeometry(0.13, 0.19, 1.85, 7);
      trunkGeo.translate(0, 0.92, 0);
      const planterGeo = new THREE.CylinderGeometry(0.58, 0.62, 0.14, 8);
      planterGeo.translate(0, 0.07, 0);

      const trunkInst = new THREE.InstancedMesh(
        trunkGeo,
        new THREE.MeshStandardMaterial({ color: 0x4b3b2c, roughness: 0.9 }),
        treeTransforms.length
      );
      const planterInst = new THREE.InstancedMesh(
        planterGeo,
        new THREE.MeshStandardMaterial({ color: 0x56616d, roughness: 0.85 }),
        treeTransforms.length
      );

      const c1 = new THREE.IcosahedronGeometry(1.32, 1);
      c1.translate(0, 2.85, 0);
      const c2 = new THREE.IcosahedronGeometry(0.98, 1);
      c2.translate(0.7, 2.45, 0.4);
      const c3 = new THREE.IcosahedronGeometry(0.92, 1);
      c3.translate(-0.65, 2.5, -0.35);
      const canopyGeo = safeMerge([c1, c2, c3])!;

      const crownInst = new THREE.InstancedMesh(
        canopyGeo,
        new THREE.MeshStandardMaterial({ color: 0x466e40, roughness: 0.82, metalness: 0.02 }),
        treeTransforms.length
      );

      treeTransforms.forEach((m, i) => {
        trunkInst.setMatrixAt(i, m);
        planterInst.setMatrixAt(i, m);
        crownInst.setMatrixAt(i, m);
      });
      trunkInst.instanceMatrix.needsUpdate = true;
      planterInst.instanceMatrix.needsUpdate = true;
      crownInst.instanceMatrix.needsUpdate = true;
      this.propsGroup.add(trunkInst, planterInst, crownInst);
    }
  }

  public setPropsVisible(visible: boolean): void {
    this.propsGroup.visible = visible;
  }
}
