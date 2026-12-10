import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import type { NetworkData, TlFrameState } from '../types';

interface ApproachVisual {
  tlId: string;
  linkIndices: number[];
  idx: number;
}

const COL_OFF = new THREE.Color(0x1b212a);
const COL_GREEN = new THREE.Color(0x18f2a8).multiplyScalar(1.5);
const COL_YELLOW = new THREE.Color(0xffbf24).multiplyScalar(1.5);
const COL_RED = new THREE.Color(0xff284d).multiplyScalar(1.5);
const COL_PRIORITY = new THREE.Color(0x00ffe0).multiplyScalar(1.65);

export class SignalManager {
  public readonly root = new THREE.Group();
  private approaches: ApproachVisual[] = [];
  private lensInst: THREE.InstancedMesh | null = null;

  constructor(net: NetworkData) {
    const poleMatrices: THREE.Matrix4[] = [];
    const lensMatrices: THREE.Matrix4[] = [];
    const dummy = new THREE.Object3D();

    for (const tl of net.trafficLights) {
      for (const app of tl.approaches) {
        const [sx, sz] = app.stopPos;
        const [dx, dz] = app.dirVec;
        const rx = -dz;
        const rz = dx;
        const poleOffset = app.width * 0.5 + 1.15;
        const px = sx - dx * 0.8 + rx * poleOffset;
        const pz = sz - dz * 0.8 + rz * poleOffset;
        const yaw = Math.atan2(-dx, -dz);

        dummy.position.set(px, 0.01, pz);
        dummy.rotation.set(0, Math.atan2(rx, rz), 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        poleMatrices.push(dummy.matrix.clone());

        const reachA = Math.min(2.6, app.width * 0.28 + 0.7);
        const reachB = Math.min(4.2, app.width * 0.58 + 0.9);
        const ax = px - rx * reachA;
        const az = pz - rz * reachA;
        const bx = px - rx * reachB;
        const bz = pz - rz * reachB;

        for (const [hx, hz] of [
          [ax, az],
          [bx, bz],
        ]) {
          for (const dy of [0.28, 0.0, -0.28]) {
            dummy.position.set(hx - dx * 0.17, 5.55 + dy, hz - dz * 0.17);
            dummy.rotation.set(0, yaw, 0);
            dummy.scale.set(1, 1, 1);
            dummy.updateMatrix();
            lensMatrices.push(dummy.matrix.clone());
          }
        }

        this.approaches.push({
          tlId: tl.id,
          linkIndices: app.linkIndices,
          idx: this.approaches.length,
        });
      }
    }

    if (poleMatrices.length > 0) {
      const basePlinth = new THREE.CylinderGeometry(0.24, 0.28, 0.42, 8);
      basePlinth.translate(0, 0.21, 0);
      const mast = new THREE.CylinderGeometry(0.09, 0.14, 5.95, 8);
      mast.translate(0, 2.97, 0);
      const arm = new THREE.BoxGeometry(0.11, 0.12, 4.4);
      arm.translate(0, 5.82, -2.1);

      const cleanSteel = [basePlinth, mast, arm].map((g) => {
        const ng = g.index ? g.toNonIndexed() : g;
        ng.computeVertexNormals();
        if (ng.getAttribute('uv')) ng.deleteAttribute('uv');
        return ng;
      });
      const steelInst = new THREE.InstancedMesh(
        mergeGeometries(cleanSteel, false)!,
        new THREE.MeshStandardMaterial({ color: 0x6b7785, metalness: 0.70, roughness: 0.34 }),
        poleMatrices.length
      );

      const headA = new THREE.BoxGeometry(0.38, 1.02, 0.30);
      headA.translate(0, 5.55, -2.2);
      const headB = new THREE.BoxGeometry(0.38, 1.02, 0.30);
      headB.translate(0, 5.55, -3.9);
      const cleanHeads = [headA, headB].map((g) => {
        const ng = g.index ? g.toNonIndexed() : g;
        ng.computeVertexNormals();
        if (ng.getAttribute('uv')) ng.deleteAttribute('uv');
        return ng;
      });
      const headsInst = new THREE.InstancedMesh(
        mergeGeometries(cleanHeads, false)!,
        new THREE.MeshStandardMaterial({ color: 0x1b222a, metalness: 0.30, roughness: 0.65 }),
        poleMatrices.length
      );

      poleMatrices.forEach((m, i) => {
        steelInst.setMatrixAt(i, m);
        headsInst.setMatrixAt(i, m);
      });
      steelInst.instanceMatrix.needsUpdate = true;
      headsInst.instanceMatrix.needsUpdate = true;
      this.root.add(steelInst, headsInst);

      const lensGeo = new THREE.CylinderGeometry(0.12, 0.12, 0.06, 12);
      lensGeo.rotateX(Math.PI * 0.5);
      this.lensInst = new THREE.InstancedMesh(
        lensGeo,
        new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false }),
        lensMatrices.length
      );
      lensMatrices.forEach((m, i) => {
        this.lensInst!.setMatrixAt(i, m);
        this.lensInst!.setColorAt(i, i % 3 === 2 ? COL_GREEN : COL_OFF);
      });
      this.lensInst.instanceMatrix.needsUpdate = true;
      if (this.lensInst.instanceColor) this.lensInst.instanceColor.needsUpdate = true;
      this.root.add(this.lensInst);
    }
  }

  public update(tls: Record<string, TlFrameState> | undefined): void {
    if (!tls || !this.lensInst) return;
    for (const app of this.approaches) {
      const info = tls[app.tlId];
      if (!info || !info.state) continue;
      let hasGreen = false;
      let hasYellow = false;
      for (const li of app.linkIndices) {
        const ch = info.state[li];
        if (ch === 'G' || ch === 'g') {
          hasGreen = true;
          break;
        }
        if (ch === 'y' || ch === 'Y') {
          hasYellow = true;
        }
      }
      const preempted = info.mode && info.mode !== 'NORMAL';
      const activeIdx = hasGreen ? 2 : hasYellow ? 1 : 0;
      const activeCol = hasGreen ? (preempted ? COL_PRIORITY : COL_GREEN) : hasYellow ? COL_YELLOW : COL_RED;

      const base = app.idx * 6;
      for (let h = 0; h < 2; h++) {
        for (let l = 0; l < 3; l++) {
          this.lensInst.setColorAt(base + h * 3 + l, l === activeIdx ? activeCol : COL_OFF);
        }
      }
    }
    if (this.lensInst.instanceColor) this.lensInst.instanceColor.needsUpdate = true;
  }
}
