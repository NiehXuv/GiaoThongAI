import * as THREE from 'three';
import type { NetworkData, Point2D, StreamFrame } from '../types';
import type { InterpVehiclePos } from '../scene/VehicleManager';
import type { Lang } from './i18n';

interface MiniMapCallbacks {
  onSelectEv: (id: string) => void;
  onFlyTo: (x: number, z: number) => void;
}

interface EvHitTarget {
  id: string;
  px: number;
  py: number;
}

const EV_COLORS: Record<string, string> = {
  fire_truck: '#ff4757',
  ambulance: '#29e3ff',
  military: '#3ee875',
  police: '#ffa928',
};

const EV_TAG: Record<Lang, Record<string, string>> = {
  en: {
    fire_truck: 'FT',
    ambulance: 'AM',
    military: 'ML',
    police: 'PD',
  },
  vi: {
    fire_truck: 'CH',
    ambulance: 'CT',
    military: 'QS',
    police: 'CA',
  },
};

const HUB_LABELS = new Set(['J26', 'J31', 'K0', 'C1', 'J8', 'J22']);

export class MiniMap {
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private countBadge: HTMLElement;
  private net: NetworkData;
  private callbacks: MiniMapCallbacks;

  private cssW = 228;
  private cssH = 214;
  private dpr = 1;
  private scale = 1;
  private ox = 0;
  private oy = 0;
  private minX = 0;
  private minZ = 0;

  private baseCanvas: HTMLCanvasElement;
  private edgePolyMap = new Map<string, Point2D[]>();
  private tlPosMap = new Map<string, Point2D>();
  private lastHits: EvHitTarget[] = [];
  private lastDrawMs = 0;
  private visible = true;
  private lang: Lang = 'en';

  constructor(
    canvas: HTMLCanvasElement,
    countBadge: HTMLElement,
    net: NetworkData,
    callbacks: MiniMapCallbacks
  ) {
    this.canvas = canvas;
    this.countBadge = countBadge;
    this.net = net;
    this.callbacks = callbacks;

    this.dpr = Math.min(2, window.devicePixelRatio || 1);
    this.cssW = canvas.width || 228;
    this.cssH = canvas.height || 214;
    canvas.width = Math.round(this.cssW * this.dpr);
    canvas.height = Math.round(this.cssH * this.dpr);
    canvas.style.width = `${this.cssW}px`;
    canvas.style.height = `${this.cssH}px`;

    this.ctx = canvas.getContext('2d')!;
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);

    const b = net.bounds;
    const spanX = Math.max(10, b.maxX - b.minX);
    const spanZ = Math.max(10, b.maxZ - b.minZ);
    const pad = 12;
    this.scale = Math.min((this.cssW - pad * 2) / spanX, (this.cssH - pad * 2) / spanZ);
    this.minX = b.minX;
    this.minZ = b.minZ;
    this.ox = (this.cssW - spanX * this.scale) * 0.5;
    this.oy = (this.cssH - spanZ * this.scale) * 0.5;

    for (const e of net.edges) {
      this.edgePolyMap.set(e.id, e.center);
    }
    for (const tl of net.trafficLights) {
      this.tlPosMap.set(tl.id, tl.pos);
    }

    this.baseCanvas = document.createElement('canvas');
    this.baseCanvas.width = canvas.width;
    this.baseCanvas.height = canvas.height;
    this.renderBaseLayer();

    this.canvas.addEventListener('click', (e) => this.handleClick(e));
    this.drawFrame(performance.now(), null, () => undefined, null, null, null);
  }

  private toCanvasX(wx: number): number {
    return this.ox + (wx - this.minX) * this.scale;
  }

  private toCanvasY(wz: number): number {
    return this.oy + (wz - this.minZ) * this.scale;
  }

  private toWorld(px: number, py: number): [number, number] {
    return [
      this.minX + (px - this.ox) / this.scale,
      this.minZ + (py - this.oy) / this.scale,
    ];
  }

  private renderBaseLayer(): void {
    const bctx = this.baseCanvas.getContext('2d')!;
    bctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);

    // Background fill
    bctx.fillStyle = '#07131c';
    bctx.fillRect(0, 0, this.cssW, this.cssH);

    // Subtle radar grid
    bctx.strokeStyle = 'rgba(0, 245, 196, 0.06)';
    bctx.lineWidth = 1;
    const step = 32;
    for (let x = step; x < this.cssW; x += step) {
      bctx.beginPath();
      bctx.moveTo(x + 0.5, 0);
      bctx.lineTo(x + 0.5, this.cssH);
      bctx.stroke();
    }
    for (let y = step; y < this.cssH; y += step) {
      bctx.beginPath();
      bctx.moveTo(0, y + 0.5);
      bctx.lineTo(this.cssW, y + 0.5);
      bctx.stroke();
    }

    // Road edges
    bctx.lineCap = 'round';
    bctx.lineJoin = 'round';
    for (const ed of this.net.edges) {
      if (ed.center.length < 2) continue;
      bctx.strokeStyle = 'rgba(130, 175, 200, 0.30)';
      bctx.lineWidth = Math.max(1.4, ed.width * this.scale);
      bctx.beginPath();
      ed.center.forEach((pt, idx) => {
        const x = this.toCanvasX(pt[0]);
        const y = this.toCanvasY(pt[1]);
        if (idx === 0) bctx.moveTo(x, y);
        else bctx.lineTo(x, y);
      });
      bctx.stroke();
    }

    // Signalised intersection dots & key hub names
    bctx.font = '600 8.5px Consolas, monospace';
    bctx.textAlign = 'center';
    bctx.textBaseline = 'bottom';
    for (const tl of this.net.trafficLights) {
      const x = this.toCanvasX(tl.pos[0]);
      const y = this.toCanvasY(tl.pos[1]);
      bctx.fillStyle = 'rgba(175, 215, 232, 0.45)';
      bctx.beginPath();
      bctx.arc(x, y, 2.0, 0, Math.PI * 2);
      bctx.fill();

      if (HUB_LABELS.has(tl.id)) {
        bctx.fillStyle = 'rgba(182, 224, 240, 0.62)';
        bctx.fillText(tl.id, x, y - 3.5);
      }
    }
  }

  public setLanguage(lang: Lang): void {
    this.lang = lang;
    this.lastDrawMs = 0;
  }

  public setVisible(v: boolean): void {
    this.visible = v;
    if (v) {
      this.lastDrawMs = 0;
    }
  }

  public clear(): void {
    this.lastHits = [];
    this.countBadge.textContent = '0 EV';
    this.lastDrawMs = 0;
    this.drawFrame(performance.now(), null, () => undefined, null, null, null);
  }

  public update(
    nowMs: number,
    frame: StreamFrame | null,
    getVeh: (id: string) => InterpVehiclePos | undefined,
    selectedEvId: string | null,
    camPos: THREE.Vector3,
    camTarget: THREE.Vector3
  ): void {
    if (!this.visible) return;
    if (nowMs - this.lastDrawMs < 33) return;
    this.lastDrawMs = nowMs;
    this.drawFrame(nowMs, frame, getVeh, selectedEvId, camPos, camTarget);
  }

  private drawFrame(
    nowMs: number,
    frame: StreamFrame | null,
    getVeh: (id: string) => InterpVehiclePos | undefined,
    selectedEvId: string | null,
    camPos: THREE.Vector3 | null,
    camTarget: THREE.Vector3 | null
  ): void {
    const ctx = this.ctx;
    ctx.drawImage(this.baseCanvas, 0, 0, this.cssW, this.cssH);
    this.lastHits = [];

    const pulse = 0.5 + 0.5 * Math.sin(nowMs * 0.008);

    if (frame) {
      // 1. Ambient civilian vehicles as subtle dots
      ctx.fillStyle = 'rgba(180, 210, 225, 0.36)';
      for (const v of frame.vehs) {
        if (v[1] >= 4) continue;
        const px = this.toCanvasX(v[2]);
        const py = this.toCanvasY(v[3]);
        ctx.fillRect(px - 0.8, py - 0.8, 1.6, 1.6);
      }

      // 2. Active AI-preempted intersections
      for (const [tlId, st] of Object.entries(frame.tls)) {
        if (!st || st.mode === 'NORMAL') continue;
        const pos = this.tlPosMap.get(tlId);
        if (!pos) continue;
        const px = this.toCanvasX(pos[0]);
        const py = this.toCanvasY(pos[1]);
        ctx.strokeStyle = `rgba(0, 245, 196, ${0.45 + 0.45 * pulse})`;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(px, py, 4.5 + pulse * 2.5, 0, Math.PI * 2);
        ctx.stroke();
      }

      // 3. Emergency vehicles: remaining routes + directional pulsing markers
      const evs = frame.evs || [];
      this.countBadge.textContent = `${evs.length} EV`;

      for (const ev of evs) {
        const col = EV_COLORS[ev.kind] || '#00f5c4';
        const interp = getVeh(ev.id);
        const wx = interp ? interp.x : ev.x;
        const wz = interp ? interp.z : ev.z;
        const rotY = interp ? interp.rotY : Math.PI - (ev.angle * Math.PI) / 180;
        const px = this.toCanvasX(wx);
        const py = this.toCanvasY(wz);

        // Remaining route polyline
        if (ev.route && ev.route.length > 0) {
          const startIdx = Math.max(0, ev.routeIndex);
          ctx.save();
          ctx.strokeStyle = col;
          ctx.globalAlpha = ev.id === selectedEvId ? 0.85 : 0.48;
          ctx.lineWidth = ev.id === selectedEvId ? 2.0 : 1.4;
          ctx.setLineDash([4, 3]);
          ctx.beginPath();
          ctx.moveTo(px, py);
          for (let ri = startIdx; ri < ev.route.length; ri++) {
            const poly = this.edgePolyMap.get(ev.route[ri]);
            if (!poly || !poly.length) continue;
            const pts = ri === startIdx ? poly.slice(Math.floor(poly.length * 0.5)) : poly;
            for (const pt of pts) {
              ctx.lineTo(this.toCanvasX(pt[0]), this.toCanvasY(pt[1]));
            }
          }
          ctx.stroke();
          ctx.restore();
        }

        // Outer pulsing radar ring
        const isSel = ev.id === selectedEvId;
        const haloR = (isSel ? 8.5 : 6.5) + pulse * 3.5;
        ctx.save();
        ctx.strokeStyle = col;
        ctx.globalAlpha = (isSel ? 0.85 : 0.55) * (1 - pulse * 0.35);
        ctx.lineWidth = isSel ? 2.0 : 1.4;
        ctx.beginPath();
        ctx.arc(px, py, haloR, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();

        // Directional chevron triangle
        const fx = Math.sin(rotY);
        const fz = Math.cos(rotY);
        const heading = Math.atan2(fz, fx);

        ctx.save();
        ctx.translate(px, py);
        ctx.rotate(heading);
        ctx.fillStyle = col;
        ctx.strokeStyle = '#041016';
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(6.5, 0);
        ctx.lineTo(-4.5, -4.0);
        ctx.lineTo(-2.5, 0);
        ctx.lineTo(-4.5, 4.0);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        ctx.restore();

        // Compact tag above EV
        const tag = EV_TAG[this.lang][ev.kind] || 'EV';
        ctx.font = '700 8.5px Consolas, monospace';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'bottom';
        ctx.fillStyle = 'rgba(5, 14, 20, 0.85)';
        ctx.fillRect(px - 9, py - 18, 18, 10);
        ctx.fillStyle = col;
        ctx.fillText(tag, px, py - 8.5);

        this.lastHits.push({ id: ev.id, px, py });
      }
    } else {
      this.countBadge.textContent = '0 EV';
    }

    // 4. Current 3D camera frustum indicator
    if (camPos && camTarget) {
      const tx = this.toCanvasX(camTarget.x);
      const tz = this.toCanvasY(camTarget.z);
      const cx = Math.max(4, Math.min(this.cssW - 4, this.toCanvasX(camPos.x)));
      const cz = Math.max(4, Math.min(this.cssH - 4, this.toCanvasY(camPos.z)));
      const dx = tx - cx;
      const dz = tz - cz;
      const d = Math.hypot(dx, dz);

      if (d > 2) {
        const ang = Math.atan2(dz, dx);
        const coneLen = Math.min(34, Math.max(14, d * 0.7));
        ctx.save();
        ctx.fillStyle = 'rgba(255, 255, 255, 0.10)';
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.40)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(cx, cz);
        ctx.lineTo(cx + Math.cos(ang - 0.36) * coneLen, cz + Math.sin(ang - 0.36) * coneLen);
        ctx.lineTo(cx + Math.cos(ang + 0.36) * coneLen, cz + Math.sin(ang + 0.36) * coneLen);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }

      // Target crosshair
      ctx.strokeStyle = 'rgba(235, 248, 255, 0.65)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(tx, tz, 3.2, 0, Math.PI * 2);
      ctx.stroke();
    }
  }

  private handleClick(ev: MouseEvent): void {
    const rect = this.canvas.getBoundingClientRect();
    const px = ev.clientX - rect.left;
    const py = ev.clientY - rect.top;

    let bestId: string | null = null;
    let bestD = 14;
    for (const hit of this.lastHits) {
      const d = Math.hypot(hit.px - px, hit.py - py);
      if (d <= bestD) {
        bestD = d;
        bestId = hit.id;
      }
    }
    if (bestId) {
      this.callbacks.onSelectEv(bestId);
      return;
    }

    const [wx, wz] = this.toWorld(px, py);
    this.callbacks.onFlyTo(wx, wz);
  }
}
