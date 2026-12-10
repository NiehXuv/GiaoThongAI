# TrafficViz3D — Standalone 3D Digital Twin (Three.js + TraCI)

Decoupled 3D web visualization layer built on top of [`mo_phong_v11`](../mo_phong_v11) (`hcm_v10` SUMO network) and [`TrafficDensityAnalysis`](../TrafficDensityAnalysis), leaving all original simulation files unmodified.

---

## Setup & Run Guide

### 1. Python Prerequisites

Activate your SUMO/Python environment (Python 3.10–3.12+) and ensure `mo_phong_v11` dependencies are installed:

```powershell
pip install eclipse-sumo traci sumolib numpy pyproj
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

### 2. Install & Build the Frontend

From `TrafficViz3D/frontend`:

```powershell
cd TrafficViz3D\frontend
npm install
npm run build
```

Useful frontend npm scripts:
- `npm run build` — Runs `tsc --noEmit` and bundles production assets into `frontend/dist/`.
- `npm run generate-models` — Re-generates the 8 procedural low-poly `.glb` models in `frontend/public/models/`.
- `npm run dev` — Starts the Vite dev server (pair with `python start_viz3d.py --no-browser`).

### 3. Start the 3D Server

From `TrafficViz3D/`:

```powershell
cd ..
python start_viz3d.py
```

Opens **`http://localhost:8766`** automatically.

CLI flags:
- `--port <number>` — Change HTTP port (default: `8766`)
- `--no-browser` — Do not open a browser tab automatically

Classic 2D helper view remains available at `http://localhost:8766/classic`.

---

## Key Features

- **Lightweight Daylight 3D Scene**: Rendered with Three.js over the `918 m × 906 m` District 1 corridor (74 normal edges, 18 signalised junctions, zebra crosswalks, sidewalks, overhead dual-head 3-lamp signals, trees, and streetlamps) without heavy shadow maps for smooth 100+ FPS laptop performance.
- **8 Procedural `.glb` Vehicle Types (`InstancedMesh`)**: Motorbike (with rider), sedan, bus, van/light truck, fire truck, ambulance, military vehicle, and police cruiser with alternating EV beacons and smooth client-side interpolation from SUMO's `0.5 s` step.
- **AI Green Wave & Pulsing Junctions**: Straight lane-aligned + corner-filleted emerald guidance ribbons paired with pulsing junction rings and floating AR badges whenever `ev_layer` activates signal priority.
- **17 Traffic-Light-Mounted CCTV Viewpoints (`📷 CCTV`)**: View simulated traffic directly from CCTV cameras attached to existing signal poles, cycle cameras with `◀ / ▶` (or `[` / `]`), flip viewing direction (`⇄ Flip View`), or click `📷` badges / table rows.
- **Interactive Priority EV Mini-map**: Tracks active EVs, dashed remaining routes, active AI intersections, ambient vehicles, and camera frustum. Click any EV to follow in 3D or click any road to fly the camera there.
- **Traffic Volume Multiplier (`x0.5` → `x5`)**: Scale civilian traffic density up to `x5` on all **23 preset scenarios** as well as the **Custom Scenario Builder**, synced across both live runs and cached baselines.
- **Full `mo_phong_v11` Parity & EN/VI Toggle**: Preserves all scenarios, base controllers (`fixed`, `act`, `mp`, `rl`), EV modes (`0`–`3`), Time-of-Day signals, live `traffic_by_capture.csv` import, baseline comparison KPIs & SVG chart, event logs, HTML report export, Presentation Mode (`H`), and 1-click **English / Vietnamese (`🌐 EN` / `🌐 VI`)** switching.
