import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { VehTuple } from '../types';

const VTYPE_NAMES = [
  'motorbike',
  'car',
  'bus',
  'van_truck',
  'ev_fire',
  'ev_ambulance',
  'ev_military',
  'ev_police',
] as const;

const POOL_CAPACITY = [1600, 1600, 220, 320, 32, 32, 32, 32];
const MAX_SHADOWS = 3800;

const CAR_PALETTE = [
  new THREE.Color(0xeef3f8),
  new THREE.Color(0xb8c4d0),
  new THREE.Color(0x4b5866),
  new THREE.Color(0xcc3b3b),
  new THREE.Color(0x2c6bc2),
  new THREE.Color(0xe2a829),
  new THREE.Color(0x2d3744),
  new THREE.Color(0x5b8cb5),
];

const MOTO_PALETTE = [
  new THREE.Color(0xd13e36),
  new THREE.Color(0x3174bd),
  new THREE.Color(0xe6ecf2),
  new THREE.Color(0x37414f),
  new THREE.Color(0xda9b28),
  new THREE.Color(0x2f9473),
];

const VAN_PALETTE = [
  new THREE.Color(0xecf0f5),
  new THREE.Color(0xbac4ce),
  new THREE.Color(0x3a6494),
  new THREE.Color(0x636f7c),
];

const SHADOW_FOOTPRINT: Array<[number, number]> = [
  [0.98, 2.15],
  [2.15, 4.75],
  [2.85, 11.1],
  [2.30, 6.15],
  [2.65, 8.25],
  [2.38, 5.85],
  [2.40, 6.25],
  [2.20, 5.15],
];

// [lateral half-span factor, rear Z offset from front bumper, height]
const BRAKE_LAMP_POSE: Array<[number, number, number]> = [
  [0.10, -1.78, 0.68],
  [0.68, -4.34, 0.72],
  [0.96, -10.35, 0.96],
  [0.76, -5.62, 0.82],
];

function hashId(id: string): number {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) {
    h ^= id.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

function createShadowTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 64;
  const ctx = c.getContext('2d')!;
  const g = ctx.createRadialGradient(32, 32, 4, 32, 32, 30);
  g.addColorStop(0, 'rgba(8, 12, 18, 0.68)');
  g.addColorStop(0.55, 'rgba(8, 12, 18, 0.30)');
  g.addColorStop(1, 'rgba(8, 12, 18, 0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.needsUpdate = true;
  return tex;
}

function createBeaconTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 64;
  const ctx = c.getContext('2d')!;
  const g = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.32, 'rgba(255,255,255,0.55)');
  g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.needsUpdate = true;
  return tex;
}

interface ModelPartPool {
  inst: THREE.InstancedMesh;
  tintable: boolean;
}

interface VehicleState {
  typeIdx: number;
  x: number;
  z: number;
  angle: number;
  speed: number;
  color: THREE.Color | null;
}

export interface InterpVehiclePos {
  x: number;
  z: number;
  rotY: number;
  angle: number;
  speed: number;
  typeIdx: number;
}

function lerpAngleDeg(a: number, b: number, t: number): number {
  const diff = ((b - a + 540) % 360) - 180;
  return a + diff * t;
}

export class VehicleManager {
  public readonly root = new THREE.Group();
  private pools: ModelPartPool[][] = [];
  private shadowInst: THREE.InstancedMesh;
  private brakeInst: THREE.InstancedMesh;
  private beaconSprites: Array<{ red: THREE.Sprite; blue: THREE.Sprite }> = [];
  private beaconTex: THREE.CanvasTexture;

  private prevMap = new Map<string, VehicleState>();
  private currMap = new Map<string, VehicleState>();
  private interpCache = new Map<string, InterpVehiclePos>();
  private lastFrameAt = performance.now();
  private frameIntervalMs = 200;
  private ready = false;

  private dummy = new THREE.Object3D();
  private shadowDummy = new THREE.Object3D();

  constructor() {
    const shadowGeo = new THREE.PlaneGeometry(1, 1);
    shadowGeo.rotateX(-Math.PI * 0.5);
    shadowGeo.translate(0, 0, -0.5);
    this.shadowInst = new THREE.InstancedMesh(
      shadowGeo,
      new THREE.MeshBasicMaterial({
        map: createShadowTexture(),
        transparent: true,
        depthWrite: false,
      }),
      MAX_SHADOWS
    );
    this.shadowInst.count = 0;
    this.shadowInst.frustumCulled = false;
    this.root.add(this.shadowInst);

    // Twin rear brake-lamp geometry (glows when decelerating or stopped)
    const leftLamp = new THREE.BoxGeometry(0.26, 0.14, 0.10);
    leftLamp.translate(-0.5, 0, 0);
    const rightLamp = new THREE.BoxGeometry(0.26, 0.14, 0.10);
    rightLamp.translate(0.5, 0, 0);
    const lPos = leftLamp.getAttribute('position').array as Float32Array;
    const rPos = rightLamp.getAttribute('position').array as Float32Array;
    const mergedPos = new Float32Array(lPos.length + rPos.length);
    mergedPos.set(lPos, 0);
    mergedPos.set(rPos, lPos.length);
    const lNorm = leftLamp.getAttribute('normal').array as Float32Array;
    const rNorm = rightLamp.getAttribute('normal').array as Float32Array;
    const mergedNorm = new Float32Array(lNorm.length + rNorm.length);
    mergedNorm.set(lNorm, 0);
    mergedNorm.set(rNorm, lNorm.length);
    const lIdx = Array.from(leftLamp.getIndex()!.array);
    const vertOff = lPos.length / 3;
    const rIdx = Array.from(rightLamp.getIndex()!.array).map((v) => v + vertOff);
    const brakeGeo = new THREE.BufferGeometry();
    brakeGeo.setAttribute('position', new THREE.BufferAttribute(mergedPos, 3));
    brakeGeo.setAttribute('normal', new THREE.BufferAttribute(mergedNorm, 3));
    brakeGeo.setIndex([...lIdx, ...rIdx]);

    this.brakeInst = new THREE.InstancedMesh(
      brakeGeo,
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(2.25, 0.14, 0.18),
        toneMapped: false,
      }),
      MAX_SHADOWS
    );
    this.brakeInst.count = 0;
    this.brakeInst.frustumCulled = false;
    this.root.add(this.brakeInst);

    this.beaconTex = createBeaconTexture();
    for (let i = 0; i < 24; i++) {
      const red = new THREE.Sprite(
        new THREE.SpriteMaterial({
          map: this.beaconTex,
          color: 0xff2238,
          transparent: true,
          opacity: 0.9,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        })
      );
      const blue = new THREE.Sprite(
        new THREE.SpriteMaterial({
          map: this.beaconTex,
          color: 0x1ca0ff,
          transparent: true,
          opacity: 0.9,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        })
      );
      red.visible = false;
      blue.visible = false;
      red.scale.set(1.8, 1.8, 1);
      blue.scale.set(1.8, 1.8, 1);
      this.root.add(red, blue);
      this.beaconSprites.push({ red, blue });
    }
  }

  public async loadModels(): Promise<void> {
    const loader = new GLTFLoader();
    const results = await Promise.all(VTYPE_NAMES.map((name) => loader.loadAsync(`/models/${name}.glb`)));

    results.forEach((gltf, typeIdx) => {
      const cap = POOL_CAPACITY[typeIdx];
      const partPools: ModelPartPool[] = [];
      gltf.scene.traverse((obj) => {
        if ((obj as THREE.Mesh).isMesh) {
          const m = obj as THREE.Mesh;
          const mat = (m.material as THREE.MeshStandardMaterial).clone();
          if (['body', 'bus_blue', 'bus_white', 'door_white'].includes(m.name)) {
            mat.metalness = 0.34;
            mat.roughness = 0.28;
            mat.envMapIntensity = 0.95;
          } else if (m.name === 'glass') {
            mat.metalness = 0.80;
            mat.roughness = 0.12;
            mat.envMapIntensity = 1.25;
          } else if (m.name === 'headlight' || m.name === 'taillight') {
            mat.emissiveIntensity = 1.35;
          } else if (['beacon_red', 'beacon_blue', 'route_led'].includes(m.name)) {
            mat.emissiveIntensity = 1.9;
          }

          const tintable = m.name === 'body' && (typeIdx === 0 || typeIdx === 1 || typeIdx === 3);
          const inst = new THREE.InstancedMesh(m.geometry, mat, cap);
          inst.count = 0;
          inst.frustumCulled = false;
          this.root.add(inst);
          partPools.push({ inst, tintable });
        }
      });
      this.pools[typeIdx] = partPools;
    });
    this.ready = true;
  }

  public pushFrame(vehs: VehTuple[], delayMs: number): void {
    const now = performance.now();
    const dt = now - this.lastFrameAt;
    if (dt > 18 && dt < 1200) {
      this.frameIntervalMs = this.frameIntervalMs * 0.65 + dt * 0.35;
    } else if (delayMs > 0) {
      this.frameIntervalMs = Math.max(40, delayMs);
    }
    this.lastFrameAt = now;

    this.prevMap = this.currMap;
    const nextMap = new Map<string, VehicleState>();

    for (const [id, typeIdx, x, z, angle, speed] of vehs) {
      const prev = this.prevMap.get(id);
      let color: THREE.Color | null = prev ? prev.color : null;
      if (!color && (typeIdx === 0 || typeIdx === 1 || typeIdx === 3)) {
        const h = hashId(id);
        const pal = typeIdx === 0 ? MOTO_PALETTE : typeIdx === 1 ? CAR_PALETTE : VAN_PALETTE;
        color = pal[h % pal.length];
      }
      nextMap.set(id, { typeIdx, x, z, angle, speed, color });
    }
    this.currMap = nextMap;
  }

  public clear(): void {
    this.prevMap.clear();
    this.currMap.clear();
    this.interpCache.clear();
    for (const poolGroup of this.pools) {
      for (const p of poolGroup) p.inst.count = 0;
    }
    this.shadowInst.count = 0;
    this.brakeInst.count = 0;
    for (const b of this.beaconSprites) {
      b.red.visible = false;
      b.blue.visible = false;
    }
  }

  public update(nowMs: number): void {
    if (!this.ready) return;

    const alpha = Math.max(0, Math.min(1.05, (nowMs - this.lastFrameAt) / Math.max(25, this.frameIntervalMs)));
    const counts = new Array(VTYPE_NAMES.length).fill(0);
    let shadowCount = 0;
    let brakeCount = 0;
    let beaconIdx = 0;
    const flash = Math.sin(nowMs * 0.016);

    this.interpCache.clear();

    for (const [id, curr] of this.currMap.entries()) {
      const prev = this.prevMap.get(id);
      const x = prev ? prev.x + (curr.x - prev.x) * alpha : curr.x;
      const z = prev ? prev.z + (curr.z - prev.z) * alpha : curr.z;
      const angle = prev ? lerpAngleDeg(prev.angle, curr.angle, alpha) : curr.angle;
      const speed = prev ? prev.speed + (curr.speed - prev.speed) * alpha : curr.speed;
      const rotY = Math.PI - (angle * Math.PI) / 180;

      this.interpCache.set(id, { x, z, rotY, angle, speed, typeIdx: curr.typeIdx });

      const tIdx = curr.typeIdx;
      const cap = POOL_CAPACITY[tIdx];
      const idx = counts[tIdx];
      const poolGroup = this.pools[tIdx];
      if (!poolGroup || idx >= cap) continue;

      this.dummy.position.set(x, 0.04, z);
      this.dummy.rotation.set(0, rotY, 0);
      this.dummy.scale.set(1, 1, 1);
      this.dummy.updateMatrix();

      for (const p of poolGroup) {
        p.inst.setMatrixAt(idx, this.dummy.matrix);
        if (p.tintable && curr.color) {
          p.inst.setColorAt(idx, curr.color);
        }
      }
      counts[tIdx]++;

      if (shadowCount < MAX_SHADOWS) {
        const [fw, fl] = SHADOW_FOOTPRINT[tIdx];
        this.shadowDummy.position.set(x, 0.042, z);
        this.shadowDummy.rotation.set(0, rotY, 0);
        this.shadowDummy.scale.set(fw, 1, fl);
        this.shadowDummy.updateMatrix();
        this.shadowInst.setMatrixAt(shadowCount++, this.shadowDummy.matrix);
      }

      if (tIdx < 4 && brakeCount < MAX_SHADOWS) {
        const braking = speed < 0.85 || (prev !== undefined && curr.speed < prev.speed - 0.55);
        if (braking) {
          const [span, rearZ, by] = BRAKE_LAMP_POSE[tIdx];
          const sinR = Math.sin(rotY);
          const cosR = Math.cos(rotY);
          this.shadowDummy.position.set(x + sinR * rearZ, by, z + cosR * rearZ);
          this.shadowDummy.rotation.set(0, rotY, 0);
          this.shadowDummy.scale.set(span * 2.0, 1, 1);
          this.shadowDummy.updateMatrix();
          this.brakeInst.setMatrixAt(brakeCount++, this.shadowDummy.matrix);
        }
      }

      if (tIdx >= 4 && beaconIdx < this.beaconSprites.length) {
        const sp = this.beaconSprites[beaconIdx++];
        const sinR = Math.sin(rotY);
        const cosR = Math.cos(rotY);
        const zOff = tIdx === 5 ? -2.02 : tIdx === 4 ? -0.9 : tIdx === 7 ? -2.35 : -1.55;
        const yOff = tIdx === 5 ? 2.60 : tIdx === 4 ? 2.82 : tIdx === 7 ? 1.88 : 2.42;
        const bx = x + sinR * zOff;
        const bz = z + cosR * zOff;
        const rx = cosR * 0.42;
        const rz = -sinR * 0.42;

        sp.red.visible = true;
        sp.blue.visible = true;
        sp.red.position.set(bx - rx, yOff, bz - rz);
        sp.blue.position.set(bx + rx, yOff, bz + rz);

        const redOn = flash > 0;
        (sp.red.material as THREE.SpriteMaterial).opacity = redOn ? 0.88 : 0.14;
        (sp.blue.material as THREE.SpriteMaterial).opacity = redOn ? 0.14 : 0.88;

        const sR = redOn ? 1.8 : 0.6;
        const sB = redOn ? 0.6 : 1.8;
        sp.red.scale.set(sR, sR, 1);
        sp.blue.scale.set(sB, sB, 1);
      }
    }

    for (let t = 0; t < this.pools.length; t++) {
      const c = counts[t];
      for (const p of this.pools[t]) {
        p.inst.count = c;
        p.inst.instanceMatrix.needsUpdate = true;
        if (p.tintable && p.inst.instanceColor) {
          p.inst.instanceColor.needsUpdate = true;
        }
      }
    }

    this.shadowInst.count = shadowCount;
    this.shadowInst.instanceMatrix.needsUpdate = true;
    this.brakeInst.count = brakeCount;
    this.brakeInst.instanceMatrix.needsUpdate = true;

    for (let i = beaconIdx; i < this.beaconSprites.length; i++) {
      this.beaconSprites[i].red.visible = false;
      this.beaconSprites[i].blue.visible = false;
    }
  }

  public getVehicle(id: string): InterpVehiclePos | undefined {
    return this.interpCache.get(id);
  }
}
