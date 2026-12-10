import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { CameraZoneData, NetworkData } from '../types';
import { collectTrafficLightPoles, findNearestTlPole } from './RealDataLayer';
import type { InterpVehiclePos } from './VehicleManager';

export type CameraMode = 'overview' | 'corridor' | 'follow' | 'topdown' | 'cctv' | 'free';

export class CameraRig {
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private net: NetworkData;

  private mode: CameraMode = 'corridor';
  private followVehId: string | null = null;
  private activeCamZoneIndex: number | null = null;
  private cctvFlipped = false;
  private tlPoles: Array<{ px: number; pz: number }> = [];
  private followDist = 58;
  private followHeight = 36;

  private desiredPos = new THREE.Vector3();
  private desiredTarget = new THREE.Vector3();
  private hasDesiredFly = false;
  private smoothHeading = new THREE.Vector2(0, -1);
  private headingInitialized = false;

  private onModeChange?: (mode: CameraMode) => void;

  constructor(
    camera: THREE.PerspectiveCamera,
    domElement: HTMLElement,
    net: NetworkData,
    onModeChange?: (mode: CameraMode) => void
  ) {
    this.camera = camera;
    this.net = net;
    this.onModeChange = onModeChange;
    this.tlPoles = collectTrafficLightPoles(net);

    this.controls = new OrbitControls(camera, domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.07;
    this.controls.rotateSpeed = 0.68;
    this.controls.panSpeed = 0.85;
    this.controls.zoomSpeed = 0.95;
    this.controls.maxPolarAngle = Math.PI * 0.5 - 0.07;
    this.controls.minDistance = 12;
    this.controls.maxDistance = 1250;

    this.controls.addEventListener('start', () => {
      this.hasDesiredFly = false;
      if (this.mode !== 'free') {
        this.mode = 'free';
        this.followVehId = null;
        this.onModeChange?.('free');
      }
    });

    this.setPreset('corridor', true);
  }

  public getMode(): CameraMode {
    return this.mode;
  }

  public getFollowId(): string | null {
    return this.followVehId;
  }

  public getTarget(): THREE.Vector3 {
    return this.controls.target;
  }

  public getActiveCameraZoneIndex(): number | null {
    return this.activeCamZoneIndex;
  }

  public isCctvFlipped(): boolean {
    return this.cctvFlipped;
  }

  public setPreset(preset: Exclude<CameraMode, 'free' | 'follow' | 'cctv'>, immediate = false): void {
    this.mode = preset;
    this.followVehId = null;
    this.activeCamZoneIndex = null;
    this.onModeChange?.(preset);

    const j26 = this.net.trafficLights.find((t) => t.id === 'J26');
    const j26x = j26 ? j26.pos[0] : 90;
    const j26z = j26 ? j26.pos[1] : 0;

    if (preset === 'overview') {
      this.desiredTarget.set(0, 0, 10);
      this.desiredPos.set(85, 420, 460);
    } else if (preset === 'corridor') {
      // Telephoto 3/4 view matching reference drone command perspective
      this.desiredTarget.set(j26x - 8, 0, j26z);
      this.desiredPos.set(j26x - 108, 82, j26z + 128);
    } else if (preset === 'topdown') {
      this.desiredTarget.set(0, 0, 0);
      this.desiredPos.set(0, 620, 45);
    }

    if (immediate) {
      this.camera.position.copy(this.desiredPos);
      this.controls.target.copy(this.desiredTarget);
      this.controls.update();
      this.hasDesiredFly = false;
    } else {
      this.hasDesiredFly = true;
    }
  }

  public followVehicle(vid: string): void {
    this.mode = 'follow';
    this.followVehId = vid;
    this.activeCamZoneIndex = null;
    this.hasDesiredFly = false;
    this.headingInitialized = false;
    this.onModeChange?.('follow');
  }

  public viewCameraZone(index: number, flip = false): CameraZoneData | null {
    const zones = this.net.cameraZones;
    if (!zones.length) return null;
    const safeIdx = ((index % zones.length) + zones.length) % zones.length;
    const cz = zones[safeIdx];
    const poly = cz.polyline;
    if (!poly || poly.length < 2) return null;

    const p0 = poly[0];
    const pEnd = poly[poly.length - 1];
    const dx = pEnd[0] - p0[0];
    const dz = pEnd[1] - p0[1];
    const len = Math.max(0.1, Math.hypot(dx, dz));
    const ux = dx / len;
    const uz = dz / len;

    // Default pole is mounted at the intersection/stop side ('before' -> pEnd looking upstream; 'after' -> p0 looking downstream)
    const isBefore = cz.role.toLowerCase().includes('before');
    const lookAlong = isBefore ? (flip ? 1 : -1) : (flip ? -1 : 1);
    const anchor = lookAlong < 0 ? pEnd : p0;
    const lx = ux * lookAlong;
    const lz = uz * lookAlong;
    // Mounted onto nearest traffic-light pole (within 22 m) when available and not flipped
    const nearestPole = !flip ? findNearestTlPole(this.tlPoles, anchor[0], anchor[1], 22) : null;
    if (nearestPole) {
      this.desiredPos.set(nearestPole.px + lx * 1.1, 7.6, nearestPole.pz + lz * 1.1);
    } else {
      const sx = -lz;
      const sz = lx;
      const curbOff = Math.max(4.5, cz.width * 0.52 + 2.8);
      this.desiredPos.set(
        anchor[0] + sx * curbOff - lx * 6.0,
        10.5,
        anchor[1] + sz * curbOff - lz * 6.0
      );
    }
    this.desiredTarget.set(anchor[0] + lx * 44.0, 1.6, anchor[1] + lz * 44.0);

    this.mode = 'cctv';
    this.followVehId = null;
    this.activeCamZoneIndex = safeIdx;
    this.cctvFlipped = flip;
    this.hasDesiredFly = true;
    this.onModeChange?.('cctv');
    return cz;
  }

  public cycleCameraZone(delta: number): CameraZoneData | null {
    const zones = this.net.cameraZones;
    if (!zones.length) return null;
    const cur = this.activeCamZoneIndex ?? 0;
    return this.viewCameraZone(cur + delta, this.cctvFlipped);
  }

  public toggleCctvFlip(): CameraZoneData | null {
    if (this.activeCamZoneIndex === null) return null;
    return this.viewCameraZone(this.activeCamZoneIndex, !this.cctvFlipped);
  }

  public setFollowZoom(level: 'near' | 'mid' | 'far'): void {
    if (level === 'near') {
      this.followDist = 40;
      this.followHeight = 25;
    } else if (level === 'far') {
      this.followDist = 98;
      this.followHeight = 64;
    } else {
      this.followDist = 58;
      this.followHeight = 36;
    }
  }

  public flyToPoint(x: number, z: number, distance = 92, height = 68): void {
    this.mode = 'free';
    this.followVehId = null;
    this.onModeChange?.('free');
    this.desiredTarget.set(x, 0, z);
    this.desiredPos.set(x - distance * 0.55, height, z + distance * 0.82);
    this.hasDesiredFly = true;
  }

  public update(dtSec: number, getVeh: (id: string) => InterpVehiclePos | undefined): void {
    const dt = Math.min(0.1, Math.max(0.001, dtSec));

    if (this.mode === 'follow' && this.followVehId) {
      const v = getVeh(this.followVehId);
      if (v) {
        const fx = Math.sin(v.rotY);
        const fz = Math.cos(v.rotY);
        if (!this.headingInitialized) {
          this.smoothHeading.set(fx, fz);
          this.headingInitialized = true;
        } else {
          const hk = 1 - Math.exp(-2.1 * dt);
          this.smoothHeading.x += (fx - this.smoothHeading.x) * hk;
          this.smoothHeading.y += (fz - this.smoothHeading.y) * hk;
          this.smoothHeading.normalize();
        }

        const hx = this.smoothHeading.x;
        const hz = this.smoothHeading.y;
        this.desiredTarget.set(v.x + hx * 32, 1.5, v.z + hz * 32);
        this.desiredPos.set(v.x - hx * this.followDist, this.followHeight, v.z - hz * this.followDist);

        const pk = 1 - Math.exp(-4.2 * dt);
        const tk = 1 - Math.exp(-5.4 * dt);
        this.camera.position.lerp(this.desiredPos, pk);
        this.controls.target.lerp(this.desiredTarget, tk);
        this.controls.update();
        return;
      }
    }

    if (this.hasDesiredFly) {
      const k = 1 - Math.exp(-4.0 * dt);
      this.camera.position.lerp(this.desiredPos, k);
      this.controls.target.lerp(this.desiredTarget, k);
      if (
        this.camera.position.distanceTo(this.desiredPos) < 0.35 &&
        this.controls.target.distanceTo(this.desiredTarget) < 0.35
      ) {
        this.hasDesiredFly = false;
      }
    }

    this.controls.update();
  }
}
