import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import type { CameraZoneData, NetworkData } from '../types';
import { t, type Lang } from '../ui/i18n';
import { buildRibbonGeometry } from './NetworkBuilder';

interface PoleAnchor {
  px: number;
  pz: number;
}

export function collectTrafficLightPoles(net: NetworkData): PoleAnchor[] {
  const poles: PoleAnchor[] = [];
  for (const tl of net.trafficLights) {
    for (const app of tl.approaches) {
      const [sx, sz] = app.stopPos;
      const [dx, dz] = app.dirVec;
      const rx = -dz;
      const rz = dx;
      const poleOffset = app.width * 0.5 + 1.15;
      poles.push({
        px: sx - dx * 0.8 + rx * poleOffset,
        pz: sz - dz * 0.8 + rz * poleOffset,
      });
    }
  }
  return poles;
}

export function findNearestTlPole(poles: PoleAnchor[], x: number, z: number, maxDist = 22): PoleAnchor | null {
  let best: PoleAnchor | null = null;
  let bestD = maxDist;
  for (const p of poles) {
    const d = Math.hypot(p.px - x, p.pz - z);
    if (d <= bestD) {
      bestD = d;
      best = p;
    }
  }
  return best;
}

function colorForSpeedRatio(r: number): THREE.Color {
  if (r >= 0.72) return new THREE.Color(0x00e676); // Free-flow green
  if (r >= 0.42) return new THREE.Color(0xffca28); // Moderate yellow
  if (r >= 0.24) return new THREE.Color(0xff7043); // Slow orange
  return new THREE.Color(0xff2e55); // Heavy jam red
}

export class RealDataLayer {
  public readonly root = new THREE.Group();
  public readonly gmapsGroup = new THREE.Group();
  public readonly cameraGroup = new THREE.Group();
  public readonly polesGroup = new THREE.Group();

  private edgeMeshes = new Map<string, Array<{ mesh: THREE.Mesh; mat: THREE.MeshBasicMaterial }>>();
  private camLabels: Array<{ el: HTMLDivElement; zone: string; camera: string }> = [];
  private lang: Lang = 'en';

  constructor(net: NetworkData, onSelectCamera?: (index: number, cz: CameraZoneData) => void) {
    this.gmapsGroup.visible = false;
    this.cameraGroup.visible = false;
    this.root.add(this.gmapsGroup, this.cameraGroup, this.polesGroup);

    // 1. Google Maps 20-segment congestion overlay ribbons
    for (const seg of net.gmapsSegments) {
      for (const poly of seg.polylines) {
        const geo = buildRibbonGeometry(poly.polyline, Math.max(2.4, poly.width * 0.55), 0.056);
        if (!geo) continue;
        const mat = new THREE.MeshBasicMaterial({
          color: 0x00e676,
          transparent: true,
          opacity: 0.62,
          depthWrite: false,
        });
        const mesh = new THREE.Mesh(geo, mat);
        this.gmapsGroup.add(mesh);
        const list = this.edgeMeshes.get(poly.edge) || [];
        list.push({ mesh, mat });
        this.edgeMeshes.set(poly.edge, list);
      }
    }

    // 2. 17 Camera detection zones
    net.cameraZones.forEach((cz, idx) => {
      const geo = buildRibbonGeometry(cz.polyline, cz.width + 0.6, 0.052);
      if (!geo) return;
      const mat = new THREE.MeshBasicMaterial({
        color: 0x38e2ff,
        transparent: true,
        opacity: 0.34,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(geo, mat);
      this.cameraGroup.add(mesh);

      const el = document.createElement('div');
      el.className = 'cam-badge';
      el.textContent = `📷 ${cz.camera} (${cz.zone})`;
      el.style.display = 'none';
      el.style.pointerEvents = 'auto';
      el.style.cursor = 'pointer';
      el.title = `${t('cam_badge_hint', this.lang)} ${cz.camera} (${cz.zone})`;
      el.onclick = () => onSelectCamera?.(idx, cz);
      const obj = new CSS2DObject(el);
      obj.position.set(cz.center[0], 7.0, cz.center[1]);
      this.cameraGroup.add(obj);
      this.camLabels.push({ el, zone: cz.zone, camera: cz.camera });
    });

    // 3. Mount CCTV units onto nearest existing traffic-light poles (no standalone ground poles)
    const tlPoles = collectTrafficLightPoles(net);
    const poleCountMap = new Map<PoleAnchor, number>();
    const camTransforms: THREE.Matrix4[] = [];
    const dummy = new THREE.Object3D();

    for (const cz of net.cameraZones) {
      if (!cz.polyline || cz.polyline.length < 2) continue;
      const p0 = cz.polyline[0];
      const pEnd = cz.polyline[cz.polyline.length - 1];
      const dx = pEnd[0] - p0[0];
      const dz = pEnd[1] - p0[1];
      const len = Math.max(0.1, Math.hypot(dx, dz));
      const ux = dx / len;
      const uz = dz / len;
      const isBefore = cz.role.toLowerCase().includes('before');
      const lookAlong = isBefore ? -1 : 1;
      const anchor = lookAlong < 0 ? pEnd : p0;
      const nearestPole = findNearestTlPole(tlPoles, anchor[0], anchor[1], 22);
      if (!nearestPole) continue; // skip unsignalised junctions (no traffic-light pole to attach to)

      const stackIdx = poleCountMap.get(nearestPole) ?? 0;
      poleCountMap.set(nearestPole, stackIdx + 1);
      const mountY = 6.14 + stackIdx * 0.36;

      const lx = ux * lookAlong;
      const lz = uz * lookAlong;
      dummy.position.set(nearestPole.px, mountY, nearestPole.pz);
      dummy.rotation.set(0, Math.atan2(lx, lz), 0);
      dummy.scale.set(1, 1, 1);
      dummy.updateMatrix();
      camTransforms.push(dummy.matrix.clone());
    }

    if (camTransforms.length) {
      // Short collar + mounting arm clamping onto the top of the 5.95 m traffic-light mast
      const collarGeo = new THREE.CylinderGeometry(0.125, 0.125, 0.20, 8);
      const bracketArm = new THREE.BoxGeometry(0.08, 0.08, 0.36);
      bracketArm.translate(0, 0.02, 0.18);
      const bracketParts = [collarGeo, bracketArm].map((g) => {
        const ng = g.index ? g.toNonIndexed() : g;
        ng.computeVertexNormals();
        if (ng.getAttribute('uv')) ng.deleteAttribute('uv');
        return ng;
      });
      const bracketInst = new THREE.InstancedMesh(
        mergeGeometries(bracketParts, false)!,
        new THREE.MeshStandardMaterial({ color: 0x5c6a78, metalness: 0.68, roughness: 0.35 }),
        camTransforms.length
      );

      const camBodyGeo = new THREE.BoxGeometry(0.28, 0.22, 0.56);
      camBodyGeo.rotateX(0.22);
      camBodyGeo.translate(0, 0.10, 0.38);
      const camBodyInst = new THREE.InstancedMesh(
        camBodyGeo,
        new THREE.MeshStandardMaterial({ color: 0xe6edf4, metalness: 0.3, roughness: 0.35 }),
        camTransforms.length
      );

      const lensGeo = new THREE.CylinderGeometry(0.08, 0.08, 0.08, 10);
      lensGeo.rotateX(Math.PI * 0.5 + 0.22);
      lensGeo.translate(0, 0.04, 0.66);
      const lensInst = new THREE.InstancedMesh(
        lensGeo,
        new THREE.MeshStandardMaterial({ color: 0x161d24, metalness: 0.5, roughness: 0.3 }),
        camTransforms.length
      );

      const ledGeo = new THREE.BoxGeometry(0.08, 0.06, 0.04);
      ledGeo.translate(0, 0.17, 0.63);
      const ledInst = new THREE.InstancedMesh(
        ledGeo,
        new THREE.MeshBasicMaterial({ color: new THREE.Color(0.2, 1.8, 1.5), toneMapped: false }),
        camTransforms.length
      );

      camTransforms.forEach((m, i) => {
        bracketInst.setMatrixAt(i, m);
        camBodyInst.setMatrixAt(i, m);
        lensInst.setMatrixAt(i, m);
        ledInst.setMatrixAt(i, m);
      });
      bracketInst.instanceMatrix.needsUpdate = true;
      camBodyInst.instanceMatrix.needsUpdate = true;
      lensInst.instanceMatrix.needsUpdate = true;
      ledInst.instanceMatrix.needsUpdate = true;
      this.polesGroup.add(bracketInst, camBodyInst, lensInst, ledInst);
    }
  }

  public setLanguage(lang: Lang): void {
    this.lang = lang;
    for (const item of this.camLabels) {
      item.el.title = `${t('cam_badge_hint', lang)} ${item.camera} (${item.zone})`;
    }
  }

  public setPolesVisible(v: boolean): void {
    this.polesGroup.visible = v;
  }

  public setActiveCamera(index: number | null): void {
    this.camLabels.forEach((item, idx) => {
      item.el.classList.toggle('active', idx === index);
    });
  }

  public setGmapsVisible(v: boolean): void {
    this.gmapsGroup.visible = v;
  }

  public setCameraVisible(v: boolean): void {
    this.cameraGroup.visible = v;
    for (const item of this.camLabels) {
      item.el.style.display = v ? '' : 'none';
    }
  }

  public updateEdgeLoad(edgeLoad: Record<string, number> | null | undefined): void {
    if (!edgeLoad || !this.gmapsGroup.visible) return;
    for (const [edgeId, list] of this.edgeMeshes.entries()) {
      const r = edgeLoad[edgeId];
      const col = r !== undefined ? colorForSpeedRatio(r) : new THREE.Color(0x00e676);
      for (const item of list) {
        item.mat.color.lerp(col, 0.35);
      }
    }
  }
}
