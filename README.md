# GiaoThongAI — District 1 HCMC Traffic Digital Twin & 3D Visualization

An intelligent traffic signal priority simulation platform built on **Eclipse SUMO** for central **Ho Chi Minh City (District 1 — 18 signalised intersections)**, featuring Deep Reinforcement Learning (**DQN**), an **Emergency-Vehicle (EV) Preemption Layer**, real-world traffic calibration (**Google Maps** & **street cameras**), and **`TrafficViz3D`** — a standalone **Three.js WebGL 3D Digital Twin** interface.

---

## Repository Structure

| Folder / File | Purpose |
|---|---|
| [`TrafficViz3D/`](./TrafficViz3D) | Standalone 3D Digital Twin frontend (Three.js + TypeScript + Vite) and Python SSE/TraCI bridge server (**main visual interface**) |
| [`mo_phong_v11/`](./mo_phong_v11) | Core Eclipse SUMO simulation (`hcm_v10.net.xml`), DQN signal controller (`rl_ctl.py`, `rl_model.pt`), rule-based EV priority layer (`ev_layer.py`), 23 scenarios + custom mode, 2D GUI helper & benchmarks |
| [`TrafficDensityAnalysis/`](./TrafficDensityAnalysis) | Chrome extension (`GoogleMapsCapture v2.5.0`) and Python analyzer (`TrafficAnalysis`) for extracting congestion scores across 21 District 1 road segments |
| [`huong_dan_cai_dat_v11.docx`](./huong_dan_cai_dat_v11.docx) | Original Vietnamese setup guide for `mo_phong_v11` & `TrafficDensityAnalysis` |

> **Architecture note:** `TrafficViz3D` runs as an isolated wrapper that imports `mo_phong_v11` read-only without modifying the underlying simulation codebase.

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| **OS** | Windows 10/11, macOS, or Linux | Commands below use Windows PowerShell; adapt activation path on macOS/Linux |
| **Python** | **3.10 – 3.12+** (tested on 3.12 / 3.13) | Conda/Miniconda or standard `venv` |
| **Eclipse SUMO** | **1.20+** | Installed cleanly via `pip install eclipse-sumo` (no separate installer needed) |
| **Node.js & npm** | **Node 18+** (tested on v22) | Required once to install & build `TrafficViz3D/frontend` |
| **GPU** | Not required | Runs smoothly on CPU / integrated laptop graphics (`shadowMap` disabled, `InstancedMesh` pools) |

---

## Quick Start — Run `TrafficViz3D` (3D Digital Twin)

### 1. Clone the repository

```powershell
git clone https://github.com/NiehXuv/GiaoThongAI.git
cd GiaoThongAI
```

### 2. Set up the Python environment

Using **Conda** (recommended):

```powershell
conda create -n sumo_v11 python=3.12 -y
conda activate sumo_v11
pip install eclipse-sumo traci sumolib numpy pyproj
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

*(Or using standard Python `venv`: `python -m venv .venv`, activate it, and run the same `pip install` commands above. If you already have a CUDA PyTorch environment, keep it instead of installing the CPU wheel.)*

Verify the Python + SUMO environment:

```powershell
sumo --version
python -c "import torch, traci, sumolib, numpy; print('ok')"
```

### 3. Build the Three.js frontend

> Because compiled `dist/` assets are not committed to Git, run `npm install && npm run build` once before starting the server:

```powershell
cd TrafficViz3D\frontend
npm install
npm run build
cd ..\..
```

- *Optional:* `npm run generate-models` regenerates the 8 low-poly `.glb` vehicle models inside `TrafficViz3D/frontend/public/models/` (they are already included in the repo).
- *Optional (Dev HMR mode):* Run `npm run dev` in `TrafficViz3D/frontend/` alongside `python TrafficViz3D/start_viz3d.py --no-browser`.

### 4. Launch `TrafficViz3D`

From the repository root (with your Python environment activated):

```powershell
python TrafficViz3D\start_viz3d.py
```

Your browser opens automatically at **`http://localhost:8766`**.

Useful options:
- Custom port: `python TrafficViz3D\start_viz3d.py --port 9000`
- Headless start (no auto-open browser tab): `python TrafficViz3D\start_viz3d.py --no-browser`
- Classic 2D UI fallback: open `http://localhost:8766/classic` in your browser

---

## `TrafficViz3D` Features & Controls

### Camera & Viewpoints
- **Corridor / Overview / Follow EV / Top-Down**: Smooth damped transitions across the `918 m × 906 m` District 1 corridor (18 signalised junctions, 74 normal edges).
- **📷 CCTV Mode (17 Real Street Cameras)**: Inspect live traffic from virtual CCTV mounts attached directly onto the nearest traffic-light poles (`ITS 8.4`, `ITS 8.5`, `ITS 8.51`, `ITS 8.6`, `TTH 101.2`, `TTH 250`, `TTH 35.6`, `TTH 35.7`, `TTH 377`, `TTH 394`, `TTH 396`, `TTH 397`). Use **◀ / ▶** (or `[` / `]`) to cycle cameras, **Flip View** to reverse upstream/downstream, or click any `📷` badge / camera table row.
- **Interactive Priority EV Mini-map**: Bottom-right radar mini-map displaying emergency vehicles (`Fire`, `Ambulance`, `Military`, `Police`), dashed remaining routes, AI-preempted intersections, civilian traffic dots, and current camera frustum. Click any EV marker to follow it in 3D, or click anywhere on the map to fly there.

### Simulation Settings & Scaling
- **All 23 Preset Scenarios + `★ Custom` Mode**: Full parity with `mo_phong_v11`, including base controllers (`Fixed-Time`, `Actuated`, `Max-Pressure`, `DQN`), EV Priority Layer modes (`0`–`3`), Time-of-Day signals, and baseline comparison (`fixed:0`, `fixed:2`, `act:0`, `mp:0`, `rl:0`).
- **Traffic Volume Multiplier (`x0.5` → `x5.0`)**: Adjust traffic flow scale (`x0.5`, `x1`, `x2`, `x3`, `x5`) for **all 23 preset scenarios** as well as the **Custom Scenario Builder** (`Traffic Density`), updating both live SUMO runs and baseline comparisons.
- **Real-Data Overlays & Calibration**: Toggle 3D overlays for **20 Google Maps segments** and **17 camera detection zones** from `Layers ▾`, inspect side-by-side comparison tables (`Comparison`, `Camera & Maps`), import updated `traffic_by_capture.csv` files under `Real Data`, or export an **HTML summary report**.
- **Bilingual UI (EN / VI)**: Defaults to **English**; click **`🌐 EN` / `🌐 VI`** in the bottom dock at any time to switch every HUD element, table, log tag, mini-map legend, and 3D AR badge between English and Vietnamese without reloading.

### Keyboard Shortcuts
| Key | Action |
|---|---|
| `H` | Toggle Presentation Mode (hide / show all HUD panels) |
| `[` / `]` | Switch to previous / next street camera while in `📷 CCTV` mode |

---

## Running `mo_phong_v11` Directly (Optional)

All commands below run inside `mo_phong_v11/`:

```powershell
cd mo_phong_v11

# Single headless scenario run
python run.py --scenario s01_hai_den --algo rl --ev 2 --seed 1

# Single run with SUMO-GUI 2D window
python run.py --scenario s04_bon_loai_J26 --algo rl --ev 2 --seed 1 --gui --delay 100

# Original 2D web dashboard (http://localhost:8765)
python gui_helper.py

# Multi-process benchmark matrix
python benchmark.py --out kq_v11.jsonl --configs fixed,mp,rl,mp+EVv7,rl+EVv7 --procs 4
python summarize.py kq_v11.jsonl | Out-File -Encoding utf8 bang_kq_v11.md
```

---

## Troubleshooting

| Issue | Solution |
|---|---|
| `Frontend chưa được build` / 404 on `localhost:8766` | Run `npm install && npm run build` inside `TrafficViz3D/frontend/` so `dist/` exists |
| `'sumo' is not recognized` | Activate your Python environment (`conda activate sumo_v11`) and run `pip install eclipse-sumo traci sumolib` |
| Port `8766` already in use | Launch on another port: `python TrafficViz3D\start_viz3d.py --port 8768` |
| Windows `UnicodeEncodeError: 'charmap'` | Set `$env:PYTHONUTF8 = "1"` in PowerShell before running Python scripts |
| Missing `PyTorch` error when selecting `DQN` | Install CPU PyTorch: `pip install torch --index-url https://download.pytorch.org/whl/cpu` |
