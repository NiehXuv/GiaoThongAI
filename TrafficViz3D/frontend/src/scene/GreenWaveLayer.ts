import * as THREE from 'three';
import { CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import type { EdgeData, EvFrameItem, NetworkData, Point2D, TlFrameState } from '../types';
import { t, translateKind, type Lang } from '../ui/i18n';
import type { InterpVehiclePos } from './VehicleManager';

interface CurveSample {
  x: number;
  z: number;
  s: number;
  dx: number;
  dz: number;
  isTurn: boolean;
}

interface EvCurveCache {
  routeKey: string;
  samples: CurveSample[];
  totalS: number;
  lastS: number;
  smoothLat: number;
  mesh: THREE.Mesh;
  mat: THREE.ShaderMaterial;
}

function createGreenWaveMaterial(): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    toneMapped: false,
    side: THREE.DoubleSide,
    blending: THREE.NormalBlending,
    uniforms: {
      uTime: { value: 0 },
      uStartS: { value: 0 },
      uEndS: { value: 60 },
      uOpacity: { value: 0.84 },
      uColorEdge: { value: new THREE.Color(0x0ec99b) },
      uColorCore: { value: new THREE.Color(0x22f2c0) },
      uColorChevron: { value: new THREE.Color(0x9fffe8) },
    },
    vertexShader: /* glsl */ `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: /* glsl */ `
      uniform float uTime;
      uniform float uStartS;
      uniform float uEndS;
      uniform float uOpacity;
      uniform vec3 uColorEdge;
      uniform vec3 uColorCore;
      uniform vec3 uColorChevron;
      varying vec2 vUv;

      void main() {
        float u = vUv.x;
        float s = vUv.y;
        float distFromCenter = abs(u - 0.5) * 2.0;

        float core = smoothstep(1.0, 0.25, distFromCenter);
        float centerGlow = exp(-distFromCenter * distFromCenter * 3.0);

        float chevronCoord = s - distFromCenter * 1.55 - uTime * 19.0;
        float phase = fract(chevronCoord / 11.0);
        float chevron = smoothstep(0.08, 0.22, phase) * smoothstep(0.46, 0.26, phase);
        chevron *= smoothstep(0.82, 0.22, distFromCenter);

        float fadeStart = smoothstep(uStartS, uStartS + 5.0, s);
        float fadeEnd = 1.0 - smoothstep(max(uStartS + 4.0, uEndS - 5.5), uEndS + 0.4, s);
        float tipMask = smoothstep(uEndS - 4.8, uEndS - 0.8, s);

        vec3 col = mix(uColorEdge, uColorCore, centerGlow * 0.78);
        col = mix(col, uColorChevron, chevron * 0.65 + tipMask * 0.40);

        float alpha = (core * 0.78 + chevron * 0.22) * fadeStart * max(fadeEnd, tipMask * 0.92) * uOpacity;
        gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.90));
      }
    `,
  });
}

function unitDir(a: Point2D, b: Point2D): Point2D {
  const dx = b[0] - a[0];
  const dz = b[1] - a[1];
  const len = Math.hypot(dx, dz) || 1;
  return [dx / len, dz / len];
}

function polyLen2D(pts: Point2D[]): number {
  let tot = 0;
  for (let i = 1; i < pts.length; i++) {
    tot += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  }
  return tot;
}

function trimEnd2D(pts: Point2D[], trimDist: number): Point2D[] {
  if (pts.length < 2 || trimDist <= 0.1) return pts.map((p) => [p[0], p[1]]);
  const out = pts.map((p) => [p[0], p[1]] as Point2D);
  let rem = trimDist;
  while (out.length >= 2 && rem > 0) {
    const b = out[out.length - 1];
    const a = out[out.length - 2];
    const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (seg <= rem + 0.2 && out.length > 2) {
      out.pop();
      rem -= seg;
    } else if (seg > 0.2) {
      const t = Math.max(0.05, 1 - rem / seg);
      out[out.length - 1] = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      break;
    } else {
      break;
    }
  }
  return out;
}

function trimStart2D(pts: Point2D[], trimDist: number): Point2D[] {
  if (pts.length < 2 || trimDist <= 0.1) return pts.map((p) => [p[0], p[1]]);
  const out = pts.map((p) => [p[0], p[1]] as Point2D);
  let rem = trimDist;
  while (out.length >= 2 && rem > 0) {
    const a = out[0];
    const b = out[1];
    const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (seg <= rem + 0.2 && out.length > 2) {
      out.shift();
      rem -= seg;
    } else if (seg > 0.2) {
      const t = Math.min(0.95, rem / seg);
      out[0] = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      break;
    } else {
      break;
    }
  }
  return out;
}

/**
 * Build a ruler-straight piecewise spine using edge centerlines ONLY (never viaShape),
 * joining turns with smooth QuadraticBezier fillets.
 */
function buildRouteSamples(edgeMap: Map<string, EdgeData>, route: string[]): CurveSample[] {
  const edgePolys: Point2D[][] = [];
  for (const eid of route) {
    const ed = edgeMap.get(eid);
    if (ed && ed.center.length >= 2) {
      edgePolys.push(ed.center.map((p) => [p[0], p[1]]));
    }
  }
  if (!edgePolys.length) return [];

  const segments: Array<{ pts: Point2D[]; isTurn: boolean }> = [];

  for (let i = 0; i < edgePolys.length; i++) {
    let cur = edgePolys[i];
    if (i < edgePolys.length - 1) {
      const next = edgePolys[i + 1];
      const pEnd = cur[cur.length - 1];
      const d1 = unitDir(cur[cur.length - 2], pEnd);
      const pStart = next[0];
      const d2 = unitDir(pStart, next[1]);
      const dot = d1[0] * d2[0] + d1[1] * d2[1];

      if (dot > 0.92) {
        // Straight across intersection: direct linear bridge, zero swerve
        segments.push({ pts: cur, isTurn: false });
        segments.push({ pts: [pEnd, pStart], isTurn: false });
      } else {
        // Turn across intersection: pull back cleanly & fit Quadratic Bezier
        const lenA = polyLen2D(cur);
        const lenB = polyLen2D(next);
        const pullA = Math.min(6.5, lenA * 0.25);
        const pullB = Math.min(6.5, lenB * 0.25);

        cur = trimEnd2D(cur, pullA);
        const nextTrimmed = trimStart2D(next, pullB);
        edgePolys[i + 1] = nextTrimmed;

        const A = cur[cur.length - 1];
        const B = nextTrimmed[0];
        const mid: Point2D = [(pEnd[0] + pStart[0]) * 0.5, (pEnd[1] + pStart[1]) * 0.5];
        let ctrl: Point2D = mid;

        // Ray intersection: A + t1*d1 = B - t2*d2 => t1*d1 + t2*d2 = B - A
        const det = d1[0] * d2[1] - d1[1] * d2[0];
        if (Math.abs(det) > 0.08) {
          const rx = B[0] - A[0];
          const rz = B[1] - A[1];
          const t1 = (rx * d2[1] - rz * d2[0]) / det;
          if (t1 > 0 && t1 < 28) {
            const cx = A[0] + d1[0] * t1;
            const cz = A[1] + d1[1] * t1;
            if (Math.hypot(cx - mid[0], cz - mid[1]) <= 18) {
              ctrl = [cx, cz];
            }
          }
        }

        const bez = new THREE.QuadraticBezierCurve3(
          new THREE.Vector3(A[0], 0, A[1]),
          new THREE.Vector3(ctrl[0], 0, ctrl[1]),
          new THREE.Vector3(B[0], 0, B[1])
        );
        const bezPts = bez.getSpacedPoints(Math.max(6, Math.ceil(bez.getLength() / 1.0)));
        segments.push({ pts: cur, isTurn: false });
        segments.push({
          pts: bezPts.map((v) => [v.x, v.z] as Point2D),
          isTurn: true,
        });
      }
    } else {
      segments.push({ pts: cur, isTurn: false });
    }
  }

  // Uniformly resample into 1.0m spaced points preserving exact straightness and turn flags
  const samples: CurveSample[] = [];
  let totalS = 0;

  for (const seg of segments) {
    for (let j = 0; j < seg.pts.length - 1; j++) {
      const a = seg.pts[j];
      const b = seg.pts[j + 1];
      const d = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (d < 0.05) continue;
      const dx = (b[0] - a[0]) / d;
      const dz = (b[1] - a[1]) / d;
      const steps = Math.max(1, Math.ceil(d / 1.0));
      for (let k = 0; k < steps; k++) {
        const t = k / steps;
        const px = a[0] + (b[0] - a[0]) * t;
        const pz = a[1] + (b[1] - a[1]) * t;
        if (samples.length === 0) {
          samples.push({ x: px, z: pz, s: 0, dx, dz, isTurn: seg.isTurn });
        } else {
          const prev = samples[samples.length - 1];
          const stepD = Math.hypot(px - prev.x, pz - prev.z);
          if (stepD >= 0.25) {
            totalS += stepD;
            samples.push({ x: px, z: pz, s: totalS, dx, dz, isTurn: seg.isTurn });
          }
        }
      }
    }
  }

  const lastSeg = segments[segments.length - 1];
  if (lastSeg && lastSeg.pts.length >= 2) {
    const pLast = lastSeg.pts[lastSeg.pts.length - 1];
    const prev = samples[samples.length - 1];
    if (prev) {
      const stepD = Math.hypot(pLast[0] - prev.x, pLast[1] - prev.z);
      if (stepD > 0.1) {
        totalS += stepD;
        samples.push({ x: pLast[0], z: pLast[1], s: totalS, dx: prev.dx, dz: prev.dz, isTurn: lastSeg.isTurn });
      }
    }
  }
  return samples;
}

function projectOntoSamples(samples: CurveSample[], x: number, z: number, hintS: number): { s: number; lat: number } {
  let lo = 0;
  let hi = samples.length - 1;
  if (hintS > 0) {
    lo = Math.max(0, Math.floor(hintS) - 10);
    hi = Math.min(samples.length - 1, Math.ceil(hintS) + 26);
  }
  let bestIdx = lo;
  let bestD2 = Infinity;
  for (let i = lo; i <= hi; i++) {
    const d2 = (samples[i].x - x) ** 2 + (samples[i].z - z) ** 2;
    if (d2 < bestD2) {
      bestD2 = d2;
      bestIdx = i;
    }
  }
  if (bestD2 > 144 && (lo > 0 || hi < samples.length - 1)) {
    for (let i = 0; i < samples.length; i++) {
      const d2 = (samples[i].x - x) ** 2 + (samples[i].z - z) ** 2;
      if (d2 < bestD2) {
        bestD2 = d2;
        bestIdx = i;
      }
    }
  }
  const sp = samples[bestIdx];
  const nx = sp.dz;
  const nz = -sp.dx;
  const lat = Math.max(-2.2, Math.min(2.2, (x - sp.x) * nx + (z - sp.z) * nz));
  return { s: sp.s, lat };
}

function buildWindowRibbonGeometry(
  samples: CurveSample[],
  sStart: number,
  sEnd: number,
  smoothLat: number,
  width: number,
  y: number,
  withArrow: boolean
): THREE.BufferGeometry | null {
  // Binary/index lookup since samples are ~1m spaced
  let i0 = 0;
  while (i0 < samples.length - 1 && samples[i0].s < sStart) i0++;
  let i1 = i0;
  while (i1 < samples.length - 1 && samples[i1].s < sEnd) i1++;
  if (i1 - i0 < 2) return null;

  const half = width * 0.5;
  const positions: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  // Keep lateral offset CONSTANT along straight segments and smoothly ease to 0.4*lat across turns
  let turnBlend = 1.0;
  const spine: Array<{ x: number; z: number; s: number; dx: number; dz: number }> = [];
  for (let i = i0; i <= i1; i++) {
    const sp = samples[i];
    const targetBlend = sp.isTurn ? 0.35 : 1.0;
    turnBlend += (targetBlend - turnBlend) * 0.22;
    const nx = sp.dz;
    const nz = -sp.dx;
    const latShift = smoothLat * turnBlend;
    spine.push({
      x: sp.x + nx * latShift,
      z: sp.z + nz * latShift,
      s: sp.s,
      dx: sp.dx,
      dz: sp.dz,
    });
  }

  for (let i = 0; i < spine.length; i++) {
    const p = spine[i];
    const prev = spine[Math.max(0, i - 1)];
    const next = spine[Math.min(spine.length - 1, i + 1)];
    const ddx = next.x - prev.x;
    const ddz = next.z - prev.z;
    const dl = Math.hypot(ddx, ddz) || 1;
    const dx = ddx / dl;
    const dz = ddz / dl;
    const nx = dz;
    const nz = -dx;
    positions.push(p.x + nx * half, y, p.z + nz * half);
    positions.push(p.x - nx * half, y, p.z - nz * half);
    uvs.push(0, p.s, 1, p.s);
  }

  for (let i = 0; i < spine.length - 1; i++) {
    const a = i * 2;
    const b = a + 1;
    const c = a + 2;
    const d = a + 3;
    indices.push(a, b, c, b, d, c);
  }

  if (withArrow && spine.length >= 2) {
    const tip = spine[spine.length - 1];
    const prev = spine[spine.length - 2];
    const adx = tip.x - prev.x;
    const adz = tip.z - prev.z;
    const al = Math.hypot(adx, adz) || 1;
    const fx = adx / al;
    const fz = adz / al;
    const nx = fz;
    const nz = -fx;
    const arrowW = width * 1.15;
    const arrowLen = 4.2;
    const baseIdx = positions.length / 3;
    positions.push(tip.x + nx * arrowW, y, tip.z + nz * arrowW);
    positions.push(tip.x - nx * arrowW, y, tip.z - nz * arrowW);
    positions.push(tip.x + fx * arrowLen, y, tip.z + fz * arrowLen);
    uvs.push(0.2, tip.s, 0.8, tip.s, 0.5, tip.s + arrowLen);
    indices.push(baseIdx, baseIdx + 1, baseIdx + 2);
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  return geo;
}

interface LabelEntry {
  tlId: string;
  obj: CSS2DObject;
  el: HTMLDivElement;
  titleEl: HTMLSpanElement;
  subEl: HTMLSpanElement;
}

function createIntersectionPulseMaterial(): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    toneMapped: false,
    side: THREE.DoubleSide,
    blending: THREE.NormalBlending,
    uniforms: {
      uTime: { value: 0 },
      uColor: { value: new THREE.Color(0x00f5c4) },
    },
    vertexShader: /* glsl */ `
      varying vec2 vUv;
      void main() {
        vUv = uv * 2.0 - 1.0;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: /* glsl */ `
      uniform float uTime;
      uniform vec3 uColor;
      varying vec2 vUv;

      void main() {
        float r = length(vUv);
        if (r > 1.0 || r < 0.14) discard;
        float wave = fract(r * 2.2 - uTime * 0.78);
        float ring = smoothstep(0.0, 0.16, wave) * smoothstep(0.45, 0.16, wave);
        float rim = smoothstep(0.98, 0.88, r) * smoothstep(0.76, 0.88, r);
        float env = (1.0 - r) * 0.85;
        float alpha = clamp((ring * 0.65 + rim * 0.35) * env, 0.0, 0.58);
        gl_FragColor = vec4(uColor, alpha);
      }
    `,
  });
}

export class GreenWaveLayer {
  public readonly root = new THREE.Group();
  public readonly ribbonGroup = new THREE.Group();
  public readonly labelGroup = new THREE.Group();
  public readonly pulseGroup = new THREE.Group();

  private net: NetworkData;
  private edgeMap = new Map<string, EdgeData>();
  private evCache = new Map<string, EvCurveCache>();
  private labels = new Map<string, LabelEntry>();
  private pulses = new Map<string, { mesh: THREE.Mesh; mat: THREE.ShaderMaterial; active: boolean }>();
  private greenWaveEnabled = true;
  private labelsEnabled = true;
  private lang: Lang = 'en';
  private lastTls?: Record<string, TlFrameState>;

  constructor(net: NetworkData, onSelectJunction: (tlId: string) => void) {
    this.net = net;
    for (const e of net.edges) {
      this.edgeMap.set(e.id, e);
    }

    this.root.add(this.ribbonGroup);
    this.root.add(this.labelGroup);
    this.root.add(this.pulseGroup);

    const pulseGeo = new THREE.PlaneGeometry(30, 30);
    pulseGeo.rotateX(-Math.PI * 0.5);

    for (const tl of net.trafficLights) {
      const pMat = createIntersectionPulseMaterial();
      const pMesh = new THREE.Mesh(pulseGeo, pMat);
      pMesh.position.set(tl.pos[0], 0.047, tl.pos[1]);
      pMesh.visible = false;
      this.pulseGroup.add(pMesh);
      this.pulses.set(tl.id, { mesh: pMesh, mat: pMat, active: false });

      const el = document.createElement('div');
      el.className = 'ar-badge';
      el.title = `${tl.id} — ${tl.name} (${t('fly_tl_hint', this.lang)})`;

      const titleEl = document.createElement('span');
      titleEl.className = 'ar-title';
      titleEl.textContent = tl.id;

      const subEl = document.createElement('span');
      subEl.className = 'ar-sub';
      subEl.textContent = tl.name.split('×')[0]?.trim() || '';

      el.append(titleEl, subEl);
      el.addEventListener('click', (ev) => {
        ev.stopPropagation();
        onSelectJunction(tl.id);
      });

      const obj = new CSS2DObject(el);
      obj.position.set(tl.pos[0], 12.0, tl.pos[1]);
      this.labelGroup.add(obj);
      this.labels.set(tl.id, { tlId: tl.id, obj, el, titleEl, subEl });
    }
  }

  public setLanguage(lang: Lang): void {
    this.lang = lang;
    for (const tl of this.net.trafficLights) {
      const entry = this.labels.get(tl.id);
      if (entry) {
        entry.el.title = `${tl.id} — ${tl.name} (${t('fly_tl_hint', this.lang)})`;
      }
    }
    if (this.lastTls) {
      this.updateLabels(this.lastTls);
    }
  }

  public setGreenWaveVisible(v: boolean): void {
    this.greenWaveEnabled = v;
    this.ribbonGroup.visible = v;
    this.pulseGroup.visible = v;
  }

  public setLabelsVisible(v: boolean): void {
    this.labelsEnabled = v;
    this.labelGroup.visible = v;
    for (const l of this.labels.values()) {
      l.el.style.display = v ? '' : 'none';
    }
  }

  public clear(): void {
    for (const r of this.evCache.values()) {
      this.ribbonGroup.remove(r.mesh);
      r.mesh.geometry.dispose();
      r.mat.dispose();
    }
    this.evCache.clear();
    for (const p of this.pulses.values()) {
      p.active = false;
      p.mesh.visible = false;
    }
    for (const l of this.labels.values()) {
      l.el.classList.remove('is-ai');
      l.titleEl.textContent = l.tlId;
      const tl = this.net.trafficLights.find((t) => t.id === l.tlId);
      l.subEl.textContent = tl ? tl.name.split('×')[0]?.trim() || '' : '';
    }
  }

  public updateLabels(tls: Record<string, TlFrameState> | undefined): void {
    if (!tls) return;
    this.lastTls = tls;
    for (const [tlId, p] of this.pulses.entries()) {
      const info = tls[tlId];
      p.active = Boolean(info && info.mode && info.mode !== 'NORMAL');
      p.mesh.visible = this.greenWaveEnabled && p.active;
    }
    if (!this.labelsEnabled) return;
    for (const [tlId, entry] of this.labels.entries()) {
      const info = tls[tlId];
      if (!info) continue;
      const isAi = info.mode && info.mode !== 'NORMAL';
      entry.el.classList.toggle('is-ai', Boolean(isAi));
      if (isAi) {
        entry.titleEl.textContent = `${t('gw_prefix', this.lang)} · ${tlId}`;
        const topReq = info.reqs && info.reqs[0];
        if (topReq) {
          const kv = translateKind(topReq.kind, this.lang);
          entry.subEl.textContent = `${kv} · ETA ${topReq.eta.toFixed(0)}s · q=${topReq.q}`;
        } else {
          entry.subEl.textContent = info.mode;
        }
      } else {
        entry.titleEl.textContent = tlId;
        const tl = this.net.trafficLights.find((t) => t.id === tlId);
        entry.subEl.textContent = tl ? tl.name.split('×')[0]?.trim() || '' : '';
      }
    }
  }

  public updatePulses(nowMs: number): void {
    if (!this.greenWaveEnabled) return;
    const t = nowMs * 0.001;
    for (const p of this.pulses.values()) {
      if (p.active) {
        p.mat.uniforms.uTime.value = t;
      }
    }
  }

  public updateRibbons(
    evs: EvFrameItem[],
    getVeh: (id: string) => InterpVehiclePos | undefined,
    nowMs: number,
    followedId?: string | null
  ): void {
    if (!this.greenWaveEnabled) return;
    const activeIds = new Set(evs.map((e) => e.id));

    for (const [id, rec] of this.evCache.entries()) {
      if (!activeIds.has(id)) {
        this.ribbonGroup.remove(rec.mesh);
        rec.mesh.geometry.dispose();
        rec.mat.dispose();
        this.evCache.delete(id);
      }
    }

    const sorted = [...evs].sort((a, b) => a.prio - b.prio);
    const heroId = followedId || sorted[sorted.length - 1]?.id;

    for (const ev of sorted) {
      const routeKey = (ev.route || []).join(',');
      let rec = this.evCache.get(ev.id);
      if (!rec || rec.routeKey !== routeKey) {
        if (rec) {
          this.ribbonGroup.remove(rec.mesh);
          rec.mesh.geometry.dispose();
          rec.mat.dispose();
        }
        const samples = buildRouteSamples(this.edgeMap, ev.route || []);
        const mat = createGreenWaveMaterial();
        const mesh = new THREE.Mesh(new THREE.BufferGeometry(), mat);
        mesh.frustumCulled = false;
        this.ribbonGroup.add(mesh);
        rec = {
          routeKey,
          samples,
          totalS: samples.length ? samples[samples.length - 1].s : 0,
          lastS: -1,
          smoothLat: 0,
          mesh,
          mat,
        };
        this.evCache.set(ev.id, rec);
      }

      if (rec.samples.length < 3) {
        rec.mesh.visible = false;
        continue;
      }

      const interp = getVeh(ev.id);
      const ex = interp ? interp.x : ev.x;
      const ez = interp ? interp.z : ev.z;
      const proj = projectOntoSamples(rec.samples, ex, ez, rec.lastS);
      const firstHit = rec.lastS < 0;
      rec.lastS = firstHit ? proj.s : Math.max(rec.lastS, proj.s);
      rec.smoothLat = firstHit ? proj.lat : rec.smoothLat + (proj.lat - rec.smoothLat) * 0.10;

      const isHero = ev.id === heroId;
      const sStart = Math.max(0, rec.lastS - (isHero ? 10 : 4));
      const sEnd = Math.min(rec.totalS, rec.lastS + (isHero ? 56 : 28));

      const geo = buildWindowRibbonGeometry(
        rec.samples,
        sStart,
        sEnd,
        rec.smoothLat,
        isHero ? 2.0 : 1.1,
        0.055,
        isHero
      );
      if (geo) {
        rec.mesh.geometry.dispose();
        rec.mesh.geometry = geo;
        rec.mat.uniforms.uTime.value = nowMs * 0.001;
        rec.mat.uniforms.uStartS.value = sStart;
        rec.mat.uniforms.uEndS.value = sEnd;
        rec.mat.uniforms.uOpacity.value = isHero ? 0.84 : 0.28;
        rec.mesh.visible = true;
      } else {
        rec.mesh.visible = false;
      }
    }
  }
}
