import './ui/style.css';
import { api } from './api';
import { CameraRig } from './scene/CameraRig';
import { Engine } from './scene/Engine';
import { GreenWaveLayer } from './scene/GreenWaveLayer';
import { NetworkBuilder } from './scene/NetworkBuilder';
import { RealDataLayer } from './scene/RealDataLayer';
import { SignalManager } from './scene/SignalManager';
import { VehicleManager } from './scene/VehicleManager';
import type { StreamFrame, StreamStatus } from './types';
import { HudController } from './ui/HudController';
import { MiniMap } from './ui/MiniMap';

async function bootstrap() {
  const viewport = document.getElementById('viewport')!;
  const engine = new Engine(viewport);

  const net = await api.getNetwork();
  const networkBuilder = new NetworkBuilder(net);
  const signalManager = new SignalManager(net);
  const vehicleManager = new VehicleManager();

  let hud: HudController | null = null;

  const realDataLayer = new RealDataLayer(net, (idx) => {
    hud?.selectCctvCamera(idx);
  });

  const cameraRig = new CameraRig(engine.camera, engine.renderer.domElement, net, (mode) => {
    hud?.syncCameraButtons(mode);
  });

  const greenWaveLayer = new GreenWaveLayer(net, (tlId) => {
    const tl = net.trafficLights.find((t) => t.id === tlId);
    if (tl) {
      cameraRig.flyToPoint(tl.pos[0], tl.pos[1], 115, 85);
    }
  });

  engine.scene.add(
    networkBuilder.root,
    signalManager.root,
    vehicleManager.root,
    greenWaveLayer.root,
    realDataLayer.root
  );

  await vehicleManager.loadModels();

  let latestFrame: StreamFrame | null = null;

  const miniMap = new MiniMap(
    document.getElementById('minimap-canvas') as HTMLCanvasElement,
    document.getElementById('mm-ev-count') as HTMLElement,
    net,
    {
      onSelectEv: (id) => hud?.focusEvById(id),
      onFlyTo: (x, z) => cameraRig.flyToPoint(x, z, 95, 70),
    }
  );

  hud = new HudController({
    net,
    engine,
    cameraRig,
    networkBuilder,
    greenWaveLayer,
    realDataLayer,
    miniMap,
    onStartRun: () => {
      latestFrame = null;
      vehicleManager.clear();
      greenWaveLayer.clear();
      miniMap.clear();
    },
  });
  await hud.init();

  // Connect to SSE live stream from Python VizSession
  const evtSrc = new EventSource('/api/stream');
  evtSrc.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data) as StreamFrame | StreamStatus;
      if (msg.type === 'frame') {
        latestFrame = msg;
        vehicleManager.pushFrame(msg.vehs, msg.delay_ms);
        signalManager.update(msg.tls);
        greenWaveLayer.updateLabels(msg.tls);
        realDataLayer.updateEdgeLoad(msg.edgeLoad);
        hud?.onStreamFrame(msg);
      } else if (msg.type === 'status' && ['done', 'stopped', 'error'].includes(msg.phase)) {
        // Keep vehicles visible on finish or clear ribbons cleanly
        if (msg.phase === 'stopped') {
          greenWaveLayer.clear();
        }
      }
    } catch {
      // ignore malformed SSE chunk
    }
  };

  // Main 60 FPS animation loop
  let prevTime = performance.now();
  let fpsAcc = 0;
  let fpsFrames = 0;

  const animate = (now: number) => {
    requestAnimationFrame(animate);
    const dt = (now - prevTime) * 0.001;
    prevTime = now;

    fpsAcc += dt;
    fpsFrames++;
    if (fpsAcc >= 0.5) {
      hud?.setFps(fpsFrames / fpsAcc);
      fpsAcc = 0;
      fpsFrames = 0;
    }

    vehicleManager.update(now);
    greenWaveLayer.updatePulses(now);
    if (latestFrame) {
      greenWaveLayer.updateRibbons(
        latestFrame.evs,
        (id) => vehicleManager.getVehicle(id),
        now,
        cameraRig.getFollowId()
      );
    }
    cameraRig.update(dt, (id) => vehicleManager.getVehicle(id));
    miniMap.update(
      now,
      latestFrame,
      (id) => vehicleManager.getVehicle(id),
      hud?.getSelectedEvId() ?? null,
      engine.camera.position,
      cameraRig.getTarget()
    );
    engine.render();
  };

  requestAnimationFrame(animate);
}

bootstrap().catch((err) => {
  console.error('TrafficViz3D init failed:', err);
});
