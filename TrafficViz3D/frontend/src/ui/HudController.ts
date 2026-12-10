import { api } from '../api';
import type { Engine } from '../scene/Engine';
import type { CameraMode, CameraRig } from '../scene/CameraRig';
import type { GreenWaveLayer } from '../scene/GreenWaveLayer';
import type { NetworkBuilder } from '../scene/NetworkBuilder';
import type { RealDataLayer } from '../scene/RealDataLayer';
import type { LiveStatus, LogEntry, NetworkData, ScenariosMeta, SessionSnapshot, StreamFrame } from '../types';
import {
  applyStaticI18n,
  t,
  translateAlgo,
  translateBaseline,
  translateEvMode,
  translateKind,
  translateLightState,
  translateLogTag,
  translateMetricLabel,
  translatePhase,
  translateStatus,
  translateTodInfo,
  translateUnit,
  type Lang,
} from './i18n';
import type { MiniMap } from './MiniMap';

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

function esc(s: unknown): string {
  return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] || c));
}

function fmt(v: number | null | undefined, d = 1): string {
  return v == null ? '–' : Number(v).toFixed(d);
}

function cls(live: number | null | undefined, base: number | null | undefined, lower = true): string {
  if (live == null || base == null || live === base) return '';
  return (live < base) === lower ? 'good' : 'bad';
}

function nice(m: number): number {
  const p = Math.pow(10, Math.floor(Math.log10(Math.max(m, 1))));
  const f = m / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}

export interface SceneHooks {
  net: NetworkData;
  engine: Engine;
  cameraRig: CameraRig;
  networkBuilder: NetworkBuilder;
  greenWaveLayer: GreenWaveLayer;
  realDataLayer: RealDataLayer;
  miniMap?: MiniMap;
  onStartRun: () => void;
}

export class HudController {
  private meta: ScenariosMeta | null = null;
  private logCount = 0;
  private logHistory: LogEntry[] = [];
  private selectedEv: string | null = null;
  private lastPhase = 'idle';
  private evRows = new Map<string, HTMLTableRowElement>();
  private todSeq = 0;
  private seenStreamEvs = new Set<string>();
  private hooks: SceneHooks;
  private lastCamCompare: SessionSnapshot['camera'] = null;
  private lastClockStr: string | null = null;
  private lastSimT = 0;
  private lastVehCount = 0;
  private lastSnap: SessionSnapshot | null = null;
  private lastLiveStatus: LiveStatus | null = null;
  private lastTodRaw = '';
  private lang: Lang = 'en';

  constructor(hooks: SceneHooks) {
    this.hooks = hooks;
    try {
      this.lang = localStorage.getItem('viz3d_lang') === 'vi' ? 'vi' : 'en';
    } catch {
      this.lang = 'en';
    }
  }

  public async init(): Promise<void> {
    this.bindUiControls();
    this.meta = await api.getScenarios();

    this.populateMetaSelects(true);
    this.initCctvSelect();

    document.querySelectorAll('#cpanel input, #cpanel select').forEach((el) => {
      el.addEventListener('input', () => this.onCustom());
    });
    document.querySelectorAll<HTMLButtonElement>('#cpanel button[data-d]').forEach((btn) => {
      btn.onclick = () => {
        $<HTMLInputElement>('c_den').value = btn.dataset.d || '1';
        this.onCustom();
      };
    });

    const tscaleEl = $<HTMLInputElement>('tscale');
    const syncTscaleUi = (val: number) => {
      $('tscale-val').textContent = `x${val.toFixed(1)}`;
      document.querySelectorAll<HTMLButtonElement>('#tscale-box button[data-ts]').forEach((btn) => {
        btn.classList.toggle('active', Math.abs(+(btn.dataset.ts || 0) - val) < 0.05);
      });
    };
    syncTscaleUi(1);
    tscaleEl.oninput = () => {
      syncTscaleUi(+tscaleEl.value);
      this.onTod();
    };
    document.querySelectorAll<HTMLButtonElement>('#tscale-box button[data-ts]').forEach((btn) => {
      btn.onclick = () => {
        const v = +(btn.dataset.ts || '1');
        tscaleEl.value = String(v);
        syncTscaleUi(v);
        this.onTod();
      };
    });

    this.applyLanguage(this.lang);
    this.onScn();
    this.liveLoad();
    setInterval(() => this.pollState(), 500);
    setInterval(() => this.liveLoad(), 3000);
    this.pollState();
  }

  private populateMetaSelects(isInitial = false): void {
    if (!this.meta) return;
    const prevScn = isInitial ? 's01_hai_den' : $<HTMLSelectElement>('scn').value;
    const prevAlgo = isInitial ? 'rl' : $<HTMLSelectElement>('algo').value;
    const prevEvm = isInitial ? '2' : $<HTMLSelectElement>('evm').value;
    const prevBase = isInitial ? 'fixed:0' : $<HTMLSelectElement>('base').value;
    const checkedKinds = isInitial
      ? null
      : new Set([...document.querySelectorAll<HTMLInputElement>('#c_kinds input:checked')].map((i) => i.value));

    $('scn').innerHTML = this.meta.scenarios
      .map((s) => `<option value="${esc(s.name)}">${s.custom ? esc(t('custom_scn_option', this.lang)) : esc(s.name)}</option>`)
      .join('');
    $('c_kinds').innerHTML =
      esc(t('lbl_ev_types', this.lang)) +
      this.meta.kinds
        .map((k) => {
          const chk = checkedKinds === null || checkedKinds.has(k[0]) ? 'checked' : '';
          return `<label><input type="checkbox" value="${esc(k[0])}" ${chk}> ${esc(translateKind(k[0], this.lang))}</label>`;
        })
        .join('');
    $('base').innerHTML = this.meta.baselines
      .map((b) => `<option value="${esc(b[0])}">${esc(translateBaseline(b[0], b[1], this.lang))}</option>`)
      .join('');
    $('algo').innerHTML = this.meta.algos
      .map((a) => `<option value="${esc(a[0])}">${esc(translateAlgo(a[0], a[1], this.lang))}</option>`)
      .join('');
    $('evm').innerHTML = this.meta.evmodes
      .map((e) => `<option value="${e[0]}">${esc(translateEvMode(e[0], e[1], this.lang))}</option>`)
      .join('');

    if (prevScn) $<HTMLSelectElement>('scn').value = prevScn;
    if (prevAlgo) $<HTMLSelectElement>('algo').value = prevAlgo;
    if (prevEvm) $<HTMLSelectElement>('evm').value = prevEvm;
    if (prevBase) $<HTMLSelectElement>('base').value = prevBase;
  }

  private applyLanguage(lang: Lang): void {
    this.lang = lang;
    try {
      localStorage.setItem('viz3d_lang', lang);
    } catch {
      // ignore storage quota
    }
    applyStaticI18n(lang);
    this.hooks.greenWaveLayer.setLanguage(lang);
    this.hooks.realDataLayer.setLanguage(lang);
    this.hooks.miniMap?.setLanguage(lang);
    this.populateMetaSelects(false);

    $('veh-count-readout').textContent = `${this.lastVehCount} ${t('unit_veh', lang)}`;
    $('delayv').textContent = `${$<HTMLInputElement>('delay').value} ${t('unit_step', lang)}`;
    $('phase-pill').textContent = translatePhase(this.lastPhase, lang);
    $('quick-pause').textContent = this.lastPhase === 'paused' ? t('btn_resume', lang) : t('btn_pause', lang);

    if (this.lastTodRaw) {
      $('todinfo').textContent = translateTodInfo(this.lastTodRaw, lang);
    }
    this.updateScenarioDescription();
    if (this.lastLiveStatus) {
      this.renderLiveStatus(this.lastLiveStatus);
    }
    if (this.hooks.cameraRig.getMode() === 'cctv') {
      this.updateCctvOsd();
    }
    if (this.lastSnap && this.lastSnap.phase !== 'idle') {
      this.renderKpiBanner(this.lastSnap);
      this.evRows.clear();
      $('evb').innerHTML = '';
      this.renderEv(this.lastSnap);
      this.renderMetrics(this.lastSnap);
      this.renderChart(this.lastSnap);
      $('camb').dataset.h = '';
      this.renderCam(this.lastSnap);
      $('gmb').dataset.h = '';
      this.renderGm(this.lastSnap);
      this.rebuildLog();
    }
  }

  private bindUiControls(): void {
    const wireTabs = (containerId: string, bodyIds: string[]) => {
      const container = $(containerId);
      container.querySelectorAll<HTMLButtonElement>('.tab').forEach((btn) => {
        btn.onclick = () => {
          container.querySelectorAll('.tab').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          const target = 'tab-' + btn.dataset.tab;
          bodyIds.forEach((id) => {
            $(id).hidden = id !== target;
          });
        };
      });
    };
    wireTabs('left-tabs', ['tab-cfg', 'tab-live']);
    wireTabs('right-tabs', ['tab-ev', 'tab-cmp', 'tab-real', 'tab-log']);

    $('toggle-left').onclick = () => {
      $('drawer-left').classList.add('collapsed');
      $('open-left').hidden = false;
    };
    $('open-left').onclick = () => {
      $('drawer-left').classList.remove('collapsed');
      $('open-left').hidden = true;
    };
    $('toggle-right').onclick = () => {
      $('drawer-right').classList.add('collapsed');
      $('open-right').hidden = false;
      this.syncMiniTelemetryVisibility();
    };
    const openRight = () => {
      $('drawer-right').classList.remove('collapsed');
      $('open-right').hidden = true;
      $('mini-telemetry').hidden = true;
      this.syncMiniTelemetryVisibility();
    };
    $('open-right').onclick = openRight;
    $('mini-telemetry').onclick = openRight;

    const toggleHud = (hide?: boolean) => {
      const next = hide ?? !document.body.classList.contains('hud-hidden');
      document.body.classList.toggle('hud-hidden', next);
      $('btn-show-hud').hidden = !next;
    };
    $('btn-hide-hud').onclick = () => toggleHud(true);
    $('btn-show-hud').onclick = () => toggleHud(false);

    $('btn-lang').onclick = () => {
      this.applyLanguage(this.lang === 'en' ? 'vi' : 'en');
    };

    window.addEventListener('keydown', (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key.toLowerCase() === 'h') {
        toggleHud();
      } else if (e.key === '[' && this.hooks.cameraRig.getMode() === 'cctv') {
        this.cycleCctv(-1);
      } else if (e.key === ']' && this.hooks.cameraRig.getMode() === 'cctv') {
        this.cycleCctv(1);
      }
    });

    document.querySelectorAll<HTMLButtonElement>('#hud-dock button[data-cam]').forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.dataset.cam as CameraMode;
        if (mode === 'follow') {
          const targetId = this.selectedEv || [...this.seenStreamEvs][this.seenStreamEvs.size - 1];
          if (targetId) {
            this.hooks.cameraRig.followVehicle(targetId);
          }
        } else if (mode === 'cctv') {
          const sel = $<HTMLSelectElement>('cctv-select');
          const curIdx = this.hooks.cameraRig.getActiveCameraZoneIndex();
          const idx = curIdx ?? Math.max(0, +(sel.value || '0'));
          this.selectCctvCamera(idx);
        } else if (mode === 'overview' || mode === 'corridor' || mode === 'topdown') {
          this.hooks.cameraRig.setPreset(mode);
        }
      };
    });

    $<HTMLSelectElement>('cctv-select').onchange = (e) => {
      this.selectCctvCamera(+(e.target as HTMLSelectElement).value);
    };
    $('cctv-prev').onclick = () => this.cycleCctv(-1);
    $('cctv-next').onclick = () => this.cycleCctv(1);
    $('cctv-flip').onclick = () => {
      this.hooks.cameraRig.toggleCctvFlip();
      this.updateCctvOsd();
    };
    $('cctv-exit').onclick = () => {
      this.hooks.cameraRig.setPreset('corridor');
    };

    $<HTMLInputElement>('tog-gw').onchange = (e) =>
      this.hooks.greenWaveLayer.setGreenWaveVisible((e.target as HTMLInputElement).checked);
    $<HTMLInputElement>('tog-lbl').onchange = (e) =>
      this.hooks.greenWaveLayer.setLabelsVisible((e.target as HTMLInputElement).checked);
    $<HTMLInputElement>('tog-gmaps').onchange = (e) =>
      this.hooks.realDataLayer.setGmapsVisible((e.target as HTMLInputElement).checked);
    $<HTMLInputElement>('tog-cam').onchange = (e) =>
      this.hooks.realDataLayer.setCameraVisible((e.target as HTMLInputElement).checked);
    $<HTMLInputElement>('tog-props').onchange = (e) => {
      const v = (e.target as HTMLInputElement).checked;
      this.hooks.networkBuilder.setPropsVisible(v);
      this.hooks.realDataLayer.setPolesVisible(v);
    };
    $<HTMLInputElement>('tog-bloom').onchange = (e) =>
      this.hooks.engine.setBloomEnabled((e.target as HTMLInputElement).checked);
    const syncMinimap = (vis: boolean) => {
      $('minimap-box').hidden = !vis;
      $<HTMLInputElement>('tog-minimap').checked = vis;
      this.hooks.miniMap?.setVisible(vis);
    };
    $<HTMLInputElement>('tog-minimap').onchange = (e) =>
      syncMinimap((e.target as HTMLInputElement).checked);
    $('mm-close').onclick = () => syncMinimap(false);

    const pop = $('layers-popover');
    const btnLayers = $('btn-layers');
    btnLayers.onclick = (e) => {
      e.stopPropagation();
      const willOpen = pop.hidden;
      pop.hidden = !willOpen;
      btnLayers.classList.toggle('active', willOpen);
    };
    pop.onclick = (e) => e.stopPropagation();
    document.addEventListener('click', () => {
      if (!pop.hidden) {
        pop.hidden = true;
        btnLayers.classList.remove('active');
      }
    });

    $('scn').onchange = () => this.onScn();
    $('dice').onclick = () => {
      $<HTMLInputElement>('seed').value = String(1 + Math.floor(Math.random() * 9998));
    };
    ['todm', 'clock', 'day'].forEach((id) => {
      $(id).addEventListener('change', () => this.onTod());
    });

    $('quick-run').onclick = () => this.startSimulation();
    $('quick-pause').onclick = () =>
      api.cmd({ cmd: this.lastPhase === 'paused' ? 'resume' : 'pause' });
    $('quick-stop').onclick = () => api.cmd({ cmd: 'stop' });

    $<HTMLInputElement>('delay').oninput = (e) => {
      const val = +(e.target as HTMLInputElement).value;
      $('delayv').textContent = `${val} ${t('unit_step', this.lang)}`;
      api.cmd({ cmd: 'delay', ms: val });
    };

    $<HTMLSelectElement>('zoom').onchange = (e) => {
      const lvl = (e.target as HTMLSelectElement).value as 'near' | 'mid' | 'far';
      this.hooks.cameraRig.setFollowZoom(lvl);
      api.cmd({ cmd: 'zoom', level: lvl });
    };

    ['ff', 'pev', 'az'].forEach((id) => {
      $(id).onchange = () =>
        api.cmd({
          cmd: 'opts',
          ff: $<HTMLInputElement>('ff').checked,
          pause_on_ev: $<HTMLInputElement>('pev').checked,
          autozoom: $<HTMLInputElement>('az').checked,
        });
    });

    $('filters').onchange = (e) => {
      const inp = e.target as HTMLInputElement;
      if (inp.dataset.t) {
        $('log').classList.toggle(`hide-${inp.dataset.t}`, !inp.checked);
      }
    };

    $('lv_csv').addEventListener('change', () => {
      api.setLiveConfig({ csv: $<HTMLInputElement>('lv_csv').value }).then(() => this.liveLoad());
    });
    $('lv_merge').addEventListener('change', () => {
      api.setLiveConfig({ merge_old: $<HTMLSelectElement>('lv_merge').value === '1' }).then(() => this.liveLoad());
    });
    $('lv_upd').onclick = async () => {
      await api.setLiveConfig({ csv: $<HTMLInputElement>('lv_csv').value });
      const r = await api.triggerLiveUpdate();
      if (r && r.ok === false && r.error) $('lv_info').textContent = r.error;
      this.liveLoad();
    };
    $('lv_now_btn').onclick = () => {
      const n = new Date();
      const hh = String(n.getHours()).padStart(2, '0');
      const mm = String(n.getMinutes()).padStart(2, '0');
      $<HTMLSelectElement>('scn').value = 'custom';
      this.onScn();
      $<HTMLSelectElement>('todm').value = 'on';
      $<HTMLInputElement>('clock').value = `${hh}:${mm}`;
      $<HTMLSelectElement>('day').value = n.getDay() === 0 || n.getDay() === 6 ? 'weekend' : 'weekday';
      $<HTMLSelectElement>('c_od').value = 'gmaps';
      $<HTMLSelectElement>('c_mix').value = 'hcmc';
      $<HTMLInputElement>('c_den').value = '1';
      this.onCustom();
    };
    $('lv_rt').onclick = () => {
      $<HTMLInputElement>('delay').value = '500';
      $('delay').dispatchEvent(new Event('input'));
      $<HTMLInputElement>('ff').checked = false;
      $('ff').dispatchEvent(new Event('change'));
    };
  }

  private initCctvSelect(): void {
    const zones = this.hooks.net.cameraZones;
    const sel = $<HTMLSelectElement>('cctv-select');
    sel.innerHTML = zones
      .map((cz, i) => `<option value="${i}">${esc(cz.camera)} · ${esc(cz.zone)} (${esc(cz.role)})</option>`)
      .join('');
    const j26Idx = zones.findIndex((z) => z.camera === 'ITS 8.6' && z.zone === 'E0_1');
    sel.value = String(j26Idx >= 0 ? j26Idx : 0);
  }

  private updateCctvOsd(): void {
    const idx = this.hooks.cameraRig.getActiveCameraZoneIndex();
    if (idx === null) return;
    const cz = this.hooks.net.cameraZones[idx];
    if (!cz) return;
    const row = this.lastCamCompare?.rows.find((r) => r.camera === cz.camera && r.zone === cz.zone);
    const dirTxt = this.hooks.cameraRig.isCctvFlipped() ? t('cctv_dir_rev', this.lang) : t('cctv_dir_fwd', this.lang);
    const clk = this.lastClockStr ? ` · ${this.lastClockStr}` : '';
    const pcu = row ? ` · Sim ${row.sim.toFixed(1)} / Real ${row.real.toFixed(1)} PCU` : '';
    $('cctv-osd').textContent = `CAM ${cz.camera} (${cz.zone}) · ${dirTxt} · t=${this.lastSimT.toFixed(1)}s${clk}${pcu}`;
  }

  public selectCctvCamera(index: number): void {
    const cz = this.hooks.cameraRig.viewCameraZone(index, this.hooks.cameraRig.isCctvFlipped());
    if (!cz) return;
    const activeIdx = this.hooks.cameraRig.getActiveCameraZoneIndex();
    if (activeIdx !== null) {
      $<HTMLSelectElement>('cctv-select').value = String(activeIdx);
    }
    this.hooks.realDataLayer.setActiveCamera(activeIdx);
    this.updateCctvOsd();
  }

  private cycleCctv(delta: number): void {
    this.hooks.cameraRig.cycleCameraZone(delta);
    const activeIdx = this.hooks.cameraRig.getActiveCameraZoneIndex();
    if (activeIdx !== null) {
      $<HTMLSelectElement>('cctv-select').value = String(activeIdx);
    }
    this.hooks.realDataLayer.setActiveCamera(activeIdx);
    this.updateCctvOsd();
  }

  public syncCameraButtons(mode: CameraMode): void {
    document.querySelectorAll<HTMLButtonElement>('#hud-dock button[data-cam]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.cam === mode);
    });
    const isCctv = mode === 'cctv';
    $('cctv-bar').hidden = !isCctv;
    $('cctv-frame').hidden = !isCctv;
    this.hooks.realDataLayer.setActiveCamera(isCctv ? this.hooks.cameraRig.getActiveCameraZoneIndex() : null);
    if (isCctv) this.updateCctvOsd();
  }

  public setFps(fps: number): void {
    $('fps-readout').textContent = `${Math.round(fps)} FPS`;
  }

  private syncMiniTelemetryVisibility(): void {
    const rightCollapsed = $('drawer-right').classList.contains('collapsed');
    const showMini = rightCollapsed && this.lastPhase !== 'idle';
    $('mini-telemetry').hidden = !showMini;
    document.body.classList.toggle('right-open', !rightCollapsed);
    document.body.classList.toggle('has-mini-telemetry', showMini);
  }

  public getSelectedEvId(): string | null {
    return this.selectedEv;
  }

  public focusEvById(id: string): void {
    this.focusEv(id);
  }

  public onStreamFrame(frame: StreamFrame): void {
    this.lastVehCount = frame.vehs.length;
    $('veh-count-readout').textContent = `${this.lastVehCount} ${t('unit_veh', this.lang)}`;
    this.lastSimT = frame.t;
    if (frame.clock) this.lastClockStr = frame.clock;
    const az = $<HTMLInputElement>('az').checked;
    const inCctv = this.hooks.cameraRig.getMode() === 'cctv';
    for (const ev of frame.evs) {
      if (!this.seenStreamEvs.has(ev.id)) {
        this.seenStreamEvs.add(ev.id);
        this.selectedEv = ev.id;
        if (az && !inCctv) {
          this.hooks.cameraRig.followVehicle(ev.id);
        }
      }
    }

    const hero = frame.evs.find((e) => e.id === this.selectedEv) || frame.evs[frame.evs.length - 1];
    if (hero) {
      const kmh = Math.round(hero.speed * 3.6);
      $('mt-ev-name').textContent = `${translateKind(hero.kind, this.lang).toUpperCase() || hero.id}`;
      $('mt-ev-tl').textContent = hero.nextTl ? `${hero.nextTl} (${hero.nextDist ?? 0}m)` : hero.edge;
      $('mt-ev-spd').textContent = `${kmh} km/h`;
      $('mt-ev-bar').style.width = `${Math.min(100, (kmh / 65) * 100)}%`;
    }
    if (frame.vehs.length > 0) {
      let spdSum = 0;
      for (const v of frame.vehs) spdSum += v[5];
      const netKmh = Math.round((spdSum / frame.vehs.length) * 3.6);
      $('mt-net-spd').textContent = `${netKmh} km/h`;
      $('mt-net-bar').style.width = `${Math.min(100, (netKmh / 50) * 100)}%`;
    }
  }

  private todObj() {
    return {
      tod_mode: $<HTMLSelectElement>('todm').value,
      clock: $<HTMLInputElement>('clock').value || '07:30',
      day: $<HTMLSelectElement>('day').value,
    };
  }

  private customObj() {
    const kinds = [...document.querySelectorAll<HTMLInputElement>('#c_kinds input:checked')].map((i) => i.value);
    const tEnd = $<HTMLInputElement>('c_evt').value;
    return {
      end: +$<HTMLInputElement>('c_end').value,
      density: +$<HTMLInputElement>('c_den').value,
      pattern: $<HTMLSelectElement>('c_pat').value,
      od_mode: $<HTMLSelectElement>('c_od').value,
      mix: $<HTMLSelectElement>('c_mix').value,
      asym: $<HTMLSelectElement>('c_asym').value,
      n_ev: +$<HTMLInputElement>('c_nev').value,
      kinds: kinds.length ? kinds : (this.meta?.kinds.map((k) => k[0]) || []),
      ev_route: $<HTMLSelectElement>('c_evr').value,
      ev_from: +$<HTMLInputElement>('c_evf').value,
      ev_to: tEnd === '' ? null : +tEnd,
    };
  }

  private async onTod(): Promise<void> {
    const on = $<HTMLSelectElement>('todm').value === 'on';
    $<HTMLInputElement>('clock').disabled = !on;
    $<HTMLSelectElement>('day').disabled = !on;
    $('clock_l').style.opacity = on ? '1' : '0.45';
    $('day_l').style.opacity = on ? '1' : '0.45';

    const tCfg = this.todObj();
    const seq = ++this.todSeq;
    const scnVal = $<HTMLSelectElement>('scn').value;
    const tscale = scnVal === 'custom' ? 1.0 : +$<HTMLInputElement>('tscale').value;
    const q = new URLSearchParams({
      mode: tCfg.tod_mode,
      clock: tCfg.clock,
      day: tCfg.day,
      scenario: scnVal,
      traffic_scale: String(tscale),
      custom: JSON.stringify(scnVal === 'custom' ? this.customObj() : null),
    });
    try {
      const r = await api.getTod(q);
      if (seq === this.todSeq) {
        this.lastTodRaw = r.text;
        $('todinfo').textContent = translateTodInfo(r.text, this.lang);
      }
    } catch {
      // ignore transient errors
    }
  }

  private updateScenarioDescription(): void {
    const scnVal = $<HTMLSelectElement>('scn').value;
    if (scnVal === 'custom') {
      const d = +$<HTMLInputElement>('c_den').value;
      $('c_denv').textContent = `x${d.toFixed(1)}`;
      const od = $<HTMLSelectElement>('c_od').value;
      if (this.lang === 'en') {
        $('c_vph').textContent =
          od === 'gmaps'
            ? 'x1.0 = calibrated camera + Google Maps congestion level'
            : od === 'camera'
              ? 'x1.0 = measured street-camera flow at selected clock'
              : `≈ ${Math.round(1428 * d)} veh/h network inflow`;
      } else {
        $('c_vph').textContent =
          od === 'gmaps'
            ? 'x1.0 = mức hiệu chuẩn theo camera + Google Maps'
            : od === 'camera'
              ? 'x1.0 = đúng mật độ camera đo được ở khung giờ chọn'
              : `≈ ${Math.round(1428 * d)} xe/giờ vào mạng`;
      }
      $('c_asym_l').style.opacity = od === 'design' ? '1' : '0.45';
      const c = this.customObj();
      if (this.lang === 'en') {
        const odLab: Record<string, string> = {
          camera: 'street-camera calibrated',
          gmaps: 'camera + Google Maps',
          random: 'random OD pairs',
          design: '14 designed flows',
        };
        $('desc').textContent = `Custom: ${c.end}s, density x${d.toFixed(1)}, ${odLab[c.od_mode]}, ${c.mix === 'hcmc' ? 'HCMC mixed fleet' : 'cars only'}, ${c.n_ev} random EVs.`;
      } else {
        const odLab: Record<string, string> = {
          camera: 'theo camera thật',
          gmaps: 'camera + Google Maps',
          random: 'ngẫu nhiên điểm đi–đến',
          design: '14 luồng thiết kế',
        };
        $('desc').textContent = `Tự do: ${c.end}s, mật độ x${d.toFixed(1)}, ${odLab[c.od_mode]}, ${c.mix === 'hcmc' ? 'có xe máy' : 'chỉ ô tô'}, ${c.n_ev} EV ngẫu nhiên.`;
      }
      return;
    }

    const s = this.meta?.scenarios.find((x) => x.name === scnVal);
    if (!s) return;
    if (this.lang === 'en') {
      const evs = s.evs.length
        ? ` Priority EVs: ${s.evs.map((e) => `${translateKind(e.kind, 'en')}@${e.at}`).join(', ')}.`
        : s.random_evs
          ? ` ${s.random_evs} random priority EVs.`
          : t('no_ev_desc', 'en');
      $('desc').textContent = `${s.name} · Duration ${s.end}s.${evs}`;
    } else {
      const evs = s.evs.length
        ? ` Xe ưu tiên: ${s.evs.map((e) => e.kind_vi).join(', ')}.`
        : s.random_evs
          ? ` ${s.random_evs} xe ưu tiên ngẫu nhiên.`
          : t('no_ev_desc', 'vi');
      $('desc').textContent = `${s.desc}. Thời lượng ${s.end} s.${evs}`;
    }
  }

  private onCustom(): void {
    this.updateScenarioDescription();
    this.onTod();
  }

  private onScn(): void {
    const scnVal = $<HTMLSelectElement>('scn').value;
    const isC = scnVal === 'custom';
    $('cpanel').hidden = !isC;
    $('tscale-box').hidden = isC;
    if (isC) {
      this.onCustom();
      return;
    }
    const s = this.meta?.scenarios.find((x) => x.name === scnVal);
    if (!s) return;
    if (s.clock && $<HTMLSelectElement>('todm').value !== 'on') {
      $<HTMLInputElement>('clock').value = s.clock;
      $<HTMLSelectElement>('day').value = s.day || 'weekday';
    }
    this.onTod();
    this.updateScenarioDescription();
  }

  private async startSimulation(): Promise<void> {
    this.evRows.clear();
    this.seenStreamEvs.clear();
    this.logHistory = [];
    $('evb').innerHTML = '';
    $('log').innerHTML = '';
    $('err-box').hidden = true;
    this.logCount = 0;
    this.selectedEv = null;
    this.hooks.onStartRun();

    const scnVal = $<HTMLSelectElement>('scn').value;
    const res = await api.start({
      ...this.todObj(),
      scenario: scnVal,
      seed: +$<HTMLInputElement>('seed').value,
      baseline: $<HTMLSelectElement>('base').value,
      algo: $<HTMLSelectElement>('algo').value,
      ev: +$<HTMLSelectElement>('evm').value,
      custom: scnVal === 'custom' ? this.customObj() : null,
      traffic_scale: scnVal === 'custom' ? 1.0 : +$<HTMLInputElement>('tscale').value,
      gui: $<HTMLInputElement>('gui').checked,
      delay_ms: +$<HTMLInputElement>('delay').value,
      ff: $<HTMLInputElement>('ff').checked,
      pause_on_ev: $<HTMLInputElement>('pev').checked,
      autozoom: $<HTMLInputElement>('az').checked,
      zoom: $<HTMLSelectElement>('zoom').value,
    });
    if (res && res.ok === false && res.error) {
      $('todinfo').textContent = res.error;
    }
  }

  private focusEv(id: string): void {
    this.selectedEv = id;
    document.querySelectorAll('tr.ev-row').forEach((r) => r.classList.toggle('sel', (r as HTMLElement).dataset.id === id));
    this.hooks.cameraRig.followVehicle(id);
    if ($<HTMLInputElement>('gui').checked) {
      api.cmd({ cmd: 'focus', vid: id });
    }
  }

  private renderLiveStatus(s: LiveStatus): void {
    if (s.error) {
      $('lv_info').textContent = (this.lang === 'en' ? 'Error: ' : 'Lỗi: ') + s.error;
      return;
    }
    if (document.activeElement !== $('lv_csv')) $<HTMLInputElement>('lv_csv').value = s.csv;
    $<HTMLSelectElement>('lv_merge').value = s.merge_old ? '1' : '0';
    if (this.lang === 'en') {
      $('lv_now').textContent = `Current: ${s.now} · ${s.day === 'weekday' ? 'Weekday' : 'Weekend'} · Period ${s.period}`;
      const L: string[] = [];
      if (!s.exists) {
        L.push('⚠ CSV file not found at the path above.');
      } else if (s.csv_error) {
        L.push('⚠ Cannot read CSV: ' + s.csv_error);
      } else {
        L.push(`CSV: ${s.n_images} images, ${s.n_frames} valid frames, latest ${s.latest || '–'}${s.age_min != null ? ` (${s.age_min} min ago)` : ''}. Current window: ${s.frames_now} frames.`);
      }
      L.push(`Google targets in window: ${s.targets_now ? `${s.targets_now} segments` : 'none'} · Google calibration: ${s.calibrated_now ? 'ready' : 'pending'}${s.calib_time ? ` (${s.calib_time})` : ''}.`);
      if (s.last) L.push(`Last update: ${s.last.at} — ${s.last.ok ? 'success' : 'error'}.`);
      $('lv_info').textContent = L.join('\n');
    } else {
      $('lv_now').textContent = `Hiện tại: ${s.now} · ${s.day === 'weekday' ? 'Ngày thường' : 'Cuối tuần'} · Khung ${s.period_vi}`;
      const L: string[] = [];
      if (!s.exists) {
        L.push('⚠ Chưa thấy file CSV ở đường dẫn trên.');
      } else if (s.csv_error) {
        L.push('⚠ Không đọc được CSV: ' + s.csv_error);
      } else {
        L.push(`CSV: ${s.n_images} ảnh, ${s.n_frames} khung dùng được, mới nhất ${s.latest || '–'}${s.age_min != null ? ` (${s.age_min} phút trước)` : ''}. Khung hiện tại: ${s.frames_now} ảnh.`);
      }
      L.push(`Mục tiêu Google khung hiện tại: ${s.targets_now ? `${s.targets_now} đoạn` : 'chưa có'} · Hiệu chuẩn Google: ${s.calibrated_now ? 'đã có' : 'chưa'}${s.calib_time ? ` (${s.calib_time})` : ''}.`);
      if (s.last) L.push(`Cập nhật gần nhất: ${s.last.at} — ${s.last.ok ? 'thành công' : 'lỗi'}.`);
      $('lv_info').textContent = L.join('\n');
    }
    $<HTMLButtonElement>('lv_upd').disabled = s.running;
    $('lv_upd').textContent = s.running ? t('btn_lv_updating', this.lang) : t('btn_lv_upd', this.lang);
  }

  private async liveLoad(): Promise<void> {
    try {
      const s = await api.getLive();
      this.lastLiveStatus = s;
      this.renderLiveStatus(s);
      if (s.log && s.log.length) {
        const pre = $('lv_log');
        pre.hidden = false;
        const txt = s.log.join('\n');
        if (pre.textContent !== txt) {
          pre.textContent = txt;
          pre.scrollTop = pre.scrollHeight;
        }
      }
    } catch {
      // ignore transient network errors
    }
  }

  private async pollState(): Promise<void> {
    try {
      const s = await api.getState(this.logCount);
      this.lastSnap = s;
      this.lastPhase = s.phase;

      const pill = $('phase-pill');
      pill.textContent = translatePhase(s.phase, this.lang);
      pill.className = 'pill ' + s.phase;
      $('status-dot').className = 'pulse-dot ' + (s.phase === 'running' ? 'running' : '');

      const active = ['starting', 'baseline', 'running', 'paused'].includes(s.phase);
      $<HTMLButtonElement>('quick-run').disabled = active;
      $<HTMLButtonElement>('quick-pause').disabled = !(s.phase === 'running' || s.phase === 'paused');
      $('quick-pause').textContent = s.phase === 'paused' ? t('btn_resume', this.lang) : t('btn_pause', this.lang);
      $<HTMLButtonElement>('quick-stop').disabled = !active;
      $<HTMLButtonElement>('rep').disabled = s.phase === 'idle';

      this.syncMiniTelemetryVisibility();
      if (s.phase === 'idle') return;

      $('time-readout').textContent = `t = ${s.t.toFixed(1)} / ${s.end} s` + (s.clock ? ` · ${s.clock}` : '');
      $('prog-fill').style.width = `${Math.min(100, (s.t / Math.max(1, s.end)) * 100)}%`;
      this.lastSimT = s.t;
      this.lastClockStr = s.clock || null;
      this.lastCamCompare = s.camera || null;
      if (this.hooks.cameraRig.getMode() === 'cctv') this.updateCctvOsd();

      this.renderKpiBanner(s);
      this.renderEv(s);
      this.renderMetrics(s);
      this.renderChart(s);
      this.renderCam(s);
      this.renderGm(s);
      this.renderLog(s);

      if (s.error) {
        $('err-box').hidden = false;
        $('err-box').textContent = s.error;
      }
    } catch {
      // ignore transient errors
    }
  }

  private renderKpiBanner(s: SessionSnapshot): void {
    const kpi = $('kpi-main');
    if (s.phase === 'baseline') {
      kpi.textContent = t('kpi_running_baseline', this.lang);
      return;
    }
    const evMetric = s.metrics.find((m) => m.label.includes('tổng giây dừng'));
    const spdMetric = s.metrics.find((m) => m.label.includes('Tốc độ trung bình'));
    const parts: string[] = [];

    if (evMetric && evMetric.base != null && evMetric.live != null && evMetric.base > 0) {
      const pct = Math.round(((evMetric.base - evMetric.live) / evMetric.base) * 100);
      parts.push(`${t('ev_stopped_kpi', this.lang)} ${pct >= 0 ? pct : 0}% (${evMetric.live}s vs ${evMetric.base}s)`);
    } else if (evMetric && evMetric.live != null) {
      parts.push(`${t('ev_stopped_single', this.lang)} ${evMetric.live}s`);
    }
    if (spdMetric && spdMetric.live != null) {
      parts.push(`${t('net_speed_kpi', this.lang)} ${spdMetric.live} m/s`);
    }
    kpi.textContent = parts.length ? parts.join(' · ') : `${s.params?.algo?.toUpperCase() || 'AI'} ${t('kpi_active', this.lang)}`;
  }

  private renderEv(s: SessionSnapshot): void {
    if (!s.ev.length) return;
    if (!this.evRows.size) $('evb').innerHTML = '';
    for (const r of s.ev) {
      let tr = this.evRows.get(r.id);
      if (!tr) {
        tr = document.createElement('tr');
        tr.className = 'ev-row';
        tr.dataset.id = r.id;
        tr.onclick = () => this.focusEv(r.id);
        $('evb').appendChild(tr);
        this.evRows.set(r.id, tr);
      }
      const stTxt = translateLightState(r.next_state || '', this.lang);
      const nt = r.next_tl
        ? `${esc(r.next_tl)} (${r.next_dist}m) <span class="tl-${(r.next_state || 'r')[0]}">${esc(stTxt)}</span>`
        : '–';
      const sc = cls(r.stop_live, r.stop_base_now);
      const dc = r.status === 'done' ? cls(r.dur_live, r.dur_base) : '';
      const kindTxt = translateKind(r.kind, this.lang);
      const html = `
        <td><span class="dot k-${esc(r.kind)}"></span><b>${esc(r.id)}</b><div class="sub-note">${esc(kindTxt)} · ${t('prio_prefix', this.lang)} ${r.prio}</div></td>
        <td><span class="chip ${r.status}">${esc(translateStatus(r.status, this.lang))}</span></td>
        <td class="n">${r.status === 'done' || r.status === 'wait' ? '–' : fmt(r.speed)}</td>
        <td>${r.status === 'done' || r.status === 'wait' ? '–' : nt}</td>
        <td class="n"><span class="${sc}"><b>${fmt(r.stop_live)}</b></span> <span class="sub-note">/ ${fmt(r.stop_base_now)}</span></td>
        <td class="n"><span class="${dc}"><b>${fmt(r.dur_live, 0)}</b></span> <span class="sub-note">/ ${fmt(r.dur_base, 0)}</span></td>
      `;
      if (tr.dataset.h !== html) {
        tr.innerHTML = html;
        tr.dataset.h = html;
      }
      tr.classList.toggle('sel', r.id === (this.selectedEv || s.focused));
    }
  }

  private renderMetrics(s: SessionSnapshot): void {
    if (!s.metrics.length) return;
    const html = s.metrics
      .map((m) => {
        const d = m.delta;
        let c = '';
        if (d != null && m.better && d !== 0) c = (d < 0) === (m.better === 'lower') ? 'good' : 'bad';
        const unit = translateUnit(m.unit, this.lang);
        const f = (v: number | null | undefined) => (v == null ? '–' : `${v}${unit}`);
        return `<tr><td>${esc(translateMetricLabel(m.label, this.lang))}</td><td class="n">${f(m.base)}</td><td class="n"><b>${f(m.live)}</b></td><td class="n ${c}">${d == null ? '–' : (d > 0 ? '+' : '') + d}</td></tr>`;
      })
      .join('');
    const b = $('mb');
    if (b.dataset.h !== html) {
      b.innerHTML = html;
      b.dataset.h = html;
    }
    $('cmphint').textContent = s.params?.baseline === 'none' ? t('cmp_none', this.lang) : t('cmp_same_t', this.lang);
  }

  private renderChart(s: SessionSnapshot): void {
    const W = 540, H = 210, L = 36, R = 64, T = 14, B = 32, pw = W - L - R, ph = H - T - B;
    const ymax = nice(Math.max(4, ...s.live_series.map((x) => x[1]), ...s.base_series.map((x) => x[1])));
    const X = (tSec: number) => L + (tSec / Math.max(1, s.end)) * pw;
    const Y = (v: number) => T + ph - (v / ymax) * ph;
    const path = (a: Array<[number, number]>) =>
      a.map((p, i) => `${i ? 'L' : 'M'}${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}`).join(' ');

    let g = '';
    for (let i = 0; i <= 4; i++) {
      const v = (ymax * i) / 4;
      g += `<line class="gr" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end">${+v.toFixed(1)}</text>`;
    }
    const step = s.end > 600 ? 200 : 100;
    for (let tSec = 0; tSec <= s.end; tSec += step) {
      g += `<text x="${X(tSec)}" y="${T + ph + 14}" text-anchor="middle">${tSec}</text>`;
    }
    g += `<line class="ax" x1="${L}" x2="${W - R}" y1="${T + ph}" y2="${T + ph}"/>`;

    const cv: Record<string, string> = {
      fire_truck: 'var(--k-fire)',
      ambulance: 'var(--k-amb)',
      military: 'var(--k-mil)',
      police: 'var(--k-pol)',
    };
    for (const m of s.ev_marks) {
      g += `<line x1="${X(m.t)}" x2="${X(m.t)}" y1="${T}" y2="${T + ph}" stroke="${cv[m.kind]}" stroke-dasharray="3 3" opacity=".85"/>`;
    }
    if (s.base_series.length) {
      g += `<path d="${path(s.base_series)}" fill="none" stroke="#7e93a6" stroke-width="2"/>`;
      const e = s.base_series[s.base_series.length - 1];
      g += `<text x="${X(e[0]) + 5}" y="${Y(e[1]) - 6}">Base</text>`;
    }
    if (s.live_series.length) {
      g += `<path d="${path(s.live_series)}" fill="none" stroke="#00f5c4" stroke-width="2.4"/>`;
      const e = s.live_series[s.live_series.length - 1];
      g += `<circle cx="${X(e[0])}" cy="${Y(e[1])}" r="4" fill="#00f5c4"/><text x="${X(e[0]) + 6}" y="${Y(e[1]) + 14}" style="fill:#00f5c4;font-weight:700">${esc(t('chart_live', this.lang))}</text>`;
    }
    $('chart').innerHTML = g;
    const seen = [...new Set(s.ev_marks.map((m) => m.kind))];
    $('lgev').innerHTML = seen
      .map((k) => `<span><i style="background:${cv[k]};height:9px;width:2px"></i>${esc(translateKind(k, this.lang))}</span>`)
      .join(' ');
  }

  private renderCam(s: SessionSnapshot): void {
    const c = s.camera;
    if (!c) return;
    const hint = t('cam_row_hint', this.lang);
    const html =
      c.rows
        .map((r) => {
          const q = r.sim / Math.max(r.real, 0.05);
          const ok = q >= 1 / 1.5 && q <= 1.5;
          const idx = this.hooks.net.cameraZones.findIndex(
            (z) => z.camera === r.camera && z.zone === r.zone
          );
          return `<tr class="${idx >= 0 ? 'cam-row' : ''}" data-camidx="${idx}" title="${idx >= 0 ? esc(hint) : ''}"><td>${esc(r.camera)}</td><td>${esc(r.zone)}</td><td class="n">${r.real.toFixed(1)}</td><td class="n"><b>${r.sim.toFixed(1)}</b></td><td class="${ok ? 'good' : 'bad'}">×${q.toFixed(2)}</td></tr>`;
        })
        .join('') +
      `<tr><td colspan="2"><b>${esc(t('row_total', this.lang))}</b> (${c.within_50pct}/${c.n} ±50%)</td><td class="n">${c.total_real}</td><td class="n"><b>${c.total_sim}</b></td><td></td></tr>`;
    const b = $('camb');
    if (b.dataset.h !== html) {
      b.innerHTML = html;
      b.dataset.h = html;
      b.querySelectorAll<HTMLTableRowElement>('tr.cam-row').forEach((tr) => {
        tr.onclick = () => {
          const idx = +(tr.dataset.camidx ?? -1);
          if (idx >= 0) this.selectCctvCamera(idx);
        };
      });
    }
  }

  private renderGm(s: SessionSnapshot): void {
    const c = s.gmaps;
    if (!c) return;
    const lv = (v: number) => (v < 1.5 ? 'good' : v < 2.5 ? 'warn' : 'bad');
    const html =
      c.rows
        .map((r) => {
          const diff = r.target == null ? '–' : `${r.sim - r.target > 0 ? '+' : ''}${(r.sim - r.target).toFixed(1)}`;
          const ok = r.target != null && Math.abs(r.sim - r.target) <= 0.5;
          return `<tr><td>${esc(r.segment)}</td><td class="n">${r.target == null ? '–' : `<span class="${lv(r.target)}">${r.target.toFixed(1)}</span>`}</td><td class="n"><b class="${lv(r.sim)}">${r.sim.toFixed(1)}</b></td><td class="${r.target == null ? 'sub-note' : ok ? 'good' : 'bad'}">${diff}</td><td class="n">${r.pcu_per_km.toFixed(0)}</td></tr>`;
        })
        .join('') +
      (c.err != null
        ? `<tr><td><b>${esc(t('row_mean', this.lang))}</b> (${c.within_05}/${c.n} ≤0.5)</td><td class="n">${c.mean_target}</td><td class="n"><b>${c.mean_sim}</b></td><td class="n">±${c.err.toFixed(2)}</td><td></td></tr>`
        : '');
    const b = $('gmb');
    if (b.dataset.h !== html) {
      b.innerHTML = html;
      b.dataset.h = html;
    }
  }

  private appendLogEntries(entries: LogEntry[]): void {
    const el = $('log');
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    for (const l of entries) {
      const d = document.createElement('div');
      d.className = `ll ${l.tag}${l.vid ? ' v' : ''}`;
      d.innerHTML = `<span class="t">${l.t.toFixed(1)}</span><span class="g g-${esc(l.tag)}">${esc(translateLogTag(l.tag, this.lang))}</span><span>${esc(l.text)}</span>`;
      if (l.vid) d.onclick = () => this.focusEv(l.vid!);
      el.appendChild(d);
    }
    if (near) el.scrollTop = el.scrollHeight;
  }

  private rebuildLog(): void {
    $('log').innerHTML = '';
    this.appendLogEntries(this.logHistory);
  }

  private renderLog(s: SessionSnapshot): void {
    if (!s.logs.length) return;
    this.logHistory.push(...s.logs);
    this.appendLogEntries(s.logs);
    this.logCount = s.log_total;
  }
}
