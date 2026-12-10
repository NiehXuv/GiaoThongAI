export type Lang = 'en' | 'vi';

const DICT: Record<Lang, Record<string, string>> = {
  en: {
    page_title: 'AI 3D Traffic Simulation - Priority Signal Control · District 1 HCMC',
    brand_title: 'AI TRAFFIC SIGNAL PRIORITY SIMULATION',
    kpi_label: 'VS BASELINE:',
    kpi_ready: 'Ready to simulate',
    kpi_running_baseline: 'Running comparison baseline…',
    kpi_active: 'ACTIVE',

    cam_corridor: 'Corridor',
    cam_corridor_title: 'Corridor J26 3/4 view',
    cam_overview: 'Overview',
    cam_overview_title: 'Full District 1 network overview',
    cam_follow: 'Follow EV',
    cam_follow_title: 'Follow emergency vehicle',
    cam_topdown: 'Top-Down',
    cam_topdown_title: 'Top-down map view',
    cam_cctv: '📷 CCTV',
    cam_cctv_title: 'View from 17 traffic-light CCTV cameras',

    btn_run: 'Run',
    btn_pause: 'Pause',
    btn_resume: 'Resume',
    btn_stop: 'Stop',
    btn_layers: 'Layers ▾',
    btn_layers_title: 'Toggle 3D layers',
    btn_hide_hud: 'Hide HUD (H)',
    btn_show_hud: 'Show HUD (H)',
    btn_lang_label: '🌐 EN',
    btn_lang_title: 'Switch language / Chuyển Tiếng Việt',

    tog_gw: 'AI Green Wave',
    tog_lbl: 'Junction Labels',
    tog_gmaps: 'Google Maps',
    tog_cam: 'Cameras',
    tog_props: 'Trees, Lamps & CCTV',
    tog_bloom: 'Bloom',
    tog_minimap: 'Mini-map',

    cctv_flip: '⇄ Flip View',
    cctv_flip_title: 'Flip upstream / downstream view',
    cctv_exit: '✕ Exit',
    cctv_exit_title: 'Exit CCTV view',
    cctv_dir_fwd: 'FORWARD',
    cctv_dir_rev: 'REVERSE',

    tab_cfg: 'Scenario & AI',
    tab_live: 'Real Data',
    tab_ev: 'Priority EVs',
    tab_cmp: 'Comparison',
    tab_real: 'Camera & Maps',
    tab_log: 'Event Log',

    lbl_scn: 'Simulation Scenario',
    lbl_seed: 'Seed',
    lbl_algo: 'Base Controller',
    lbl_evmode: 'EV Priority Layer',
    lbl_baseline: 'Baseline Comparison',
    lbl_tod: 'Time-of-Day Signals',
    tod_scenario: 'Scenario default',
    tod_on: 'On: custom start clock',
    tod_off: 'Off: netconvert 42/3 fixed (v8)',
    lbl_clock: 'Clock Time',
    lbl_day: 'Day Type',
    day_weekday: 'Weekday',
    day_weekend: 'Weekend',
    lbl_tscale: 'Traffic Volume Scale',

    legend_custom: 'Custom Scenario Builder',
    lbl_cdur: 'Duration (300–1800s)',
    lbl_cpat: 'Demand Pattern',
    pat_const: 'Uniform across run',
    pat_surge: 'Surge (0.5→1.5→0.5)',
    lbl_cden: 'Traffic Density',
    lbl_cod: 'Vehicle Generation',
    od_camera: 'Real street cameras (hourly calibrated)',
    od_gmaps: 'Cameras + Google Maps congestion (v11)',
    od_design: '14 designed corridor flows (v6–v9)',
    od_random: 'Random origin–destination pairs',
    lbl_cmix: 'Vehicle Mix',
    mix_hcmc: 'Motorbikes + Cars + Buses + Trucks (HCMC)',
    mix_car: 'Passenger cars only (v6–v9)',
    lbl_casym: 'Directional Skew (14 flows)',
    asym_none: 'Balanced',
    asym_a: 'Heavier E4a corridor',
    asym_b: 'Heavier cross corridors',
    lbl_cnev: 'EV Count (0–20)',
    lbl_cevr: 'EV Routes',
    evr_preset: '6 preset routes',
    evr_random: 'Random (≥2 signals)',
    lbl_cevf: 'From (s)',
    lbl_cevt: 'To (s)',
    ph_auto: 'auto',
    lbl_ev_types: 'EV Types: ',

    opt_ff: 'Fast-forward until EV appears',
    opt_pev: 'Pause when EV appears',
    opt_az: 'Auto-follow EV in 3D',
    opt_gui: 'Also open SUMO-GUI 2D window',
    lbl_speed: 'Step Speed (0.5s)',
    lbl_zoom: 'EV Follow Distance',
    zoom_near: 'Near',
    zoom_mid: 'Medium',
    zoom_far: 'Far',
    btn_report: 'Export HTML Report',

    lbl_lv_csv: 'Analysis CSV file (traffic_by_capture.csv)',
    lbl_lv_merge: 'Merge archive 17–19 Nov',
    lv_merge_yes: 'Yes (fill uncaptured periods)',
    lv_merge_no: 'No (latest captures only)',
    btn_lv_upd: 'Update Real Data',
    btn_lv_updating: 'Updating…',
    btn_lv_now: 'Apply Current Clock + Google Maps',
    btn_lv_rt: 'Real-Time Speed (1× = 500 ms)',

    hint_ev_click: 'Click a row to follow in 3D and show the AI Green Wave.',
    th_veh: 'Vehicle',
    th_status: 'Status',
    th_next_tl: 'Next TL',
    th_stop: 'Stopped',
    th_dur: 'Travel',
    empty_ev: 'No data yet. Choose a scenario and click Run.',

    title_cmp: 'Baseline Comparison',
    th_metric: 'Metric',
    th_live: 'Running',
    th_delta: 'Delta',
    empty_generic: 'No data yet.',
    title_chart: 'Stopped Civilian Vehicles Over Time',
    chart_base: 'Baseline',
    chart_live: 'Running',
    cmp_none: 'no baseline selected',
    cmp_same_t: 'at matched sim time',

    title_cam_cmp: 'vs Street Cameras',
    sub_cam_cmp: '(17 zones, from min 5)',
    th_cam: 'Camera',
    th_zone: 'Zone',
    th_real: 'Real',
    th_sim: 'Sim',
    th_diff: 'Ratio',
    row_total: 'Total',

    title_gm_cmp: 'vs Google Maps',
    sub_gm_cmp: '(20 segments, level 1–4)',
    th_seg: 'Road Segment',
    th_gdiff: 'Diff',
    row_mean: 'Mean',

    log_appear: 'Appear',
    log_stop: 'Stop',
    log_priority: 'Priority',
    log_done: 'Done',
    log_signal: 'ToD Signal',
    log_info: 'System',

    mm_title: 'MINI-MAP · PRIORITY EVS',
    mm_close_title: 'Hide Mini-map',
    mm_canvas_title: 'Click an EV to follow, or click any road to fly camera',
    leg_fire: 'Fire',
    leg_amb: 'Ambulance',
    leg_mil: 'Military',
    leg_pol: 'Police',

    mt_waiting: 'WAITING FOR PRIORITY EV',
    mt_title: 'Click to expand analytics drawer',
    mt_ev: 'Priority EV',
    mt_net: 'Network Avg',
    reopen_left: '⚙ Settings',
    reopen_right: '📊 Analytics',

    unit_veh: 'veh',
    unit_step: 'ms/step',
    custom_scn_option: '★ Custom (configurable)',
    prio_prefix: 'prio',
    ev_stopped_kpi: 'EV STOP REDUCTION',
    ev_stopped_single: 'EV STOPPED',
    net_speed_kpi: 'AVG SPEED',
    gw_prefix: 'AI GREEN WAVE',
    no_ev_desc: ' No emergency vehicles (background signal optimization).',
    fly_tl_hint: 'click to fly to junction',
    cam_badge_hint: 'Click to open CCTV view for',
    cam_row_hint: 'Click to jump to this CCTV angle',
  },
  vi: {
    page_title: 'Mô phỏng AI 3D — Ưu tiên đèn tín hiệu · Quận 1 TP.HCM',
    brand_title: 'MÔ PHỎNG AI - ƯU TIÊN ĐÈN TÍN HIỆU',
    kpi_label: 'KẾT QUẢ SO VỚI BASELINE:',
    kpi_ready: 'Sẵn sàng mô phỏng',
    kpi_running_baseline: 'Đang chạy Baseline đối chiếu…',
    kpi_active: 'ĐANG HOẠT ĐỘNG',

    cam_corridor: 'Hành lang',
    cam_corridor_title: 'Góc quay hành lang J26',
    cam_overview: 'Toàn cảnh',
    cam_overview_title: 'Toàn cảnh mạng Quận 1',
    cam_follow: 'Bám EV',
    cam_follow_title: 'Bám theo xe ưu tiên',
    cam_topdown: 'Trên cao',
    cam_topdown_title: 'Góc nhìn từ trên cao',
    cam_cctv: '📷 CCTV',
    cam_cctv_title: 'Xem từ góc 17 camera giao thông thật',

    btn_run: 'Chạy',
    btn_pause: 'Tạm dừng',
    btn_resume: 'Tiếp tục',
    btn_stop: 'Dừng',
    btn_layers: 'Lớp hiển thị ▾',
    btn_layers_title: 'Bật/tắt các lớp hiển thị 3D',
    btn_hide_hud: 'Ẩn HUD (H)',
    btn_show_hud: 'Hiện HUD (H)',
    btn_lang_label: '🌐 VI',
    btn_lang_title: 'Switch to English / Chuyển sang Tiếng Anh',

    tog_gw: 'Làn sóng xanh',
    tog_lbl: 'Nhãn nút',
    tog_gmaps: 'Google Maps',
    tog_cam: 'Camera',
    tog_props: 'Cây, Đèn & CCTV',
    tog_bloom: 'Bloom',
    tog_minimap: 'Mini-map',

    cctv_flip: '⇄ Đảo chiều',
    cctv_flip_title: 'Đảo chiều nhìn xuôi / ngược chiều',
    cctv_exit: '✕ Thoát',
    cctv_exit_title: 'Thoát góc nhìn CCTV',
    cctv_dir_fwd: 'XUÔI',
    cctv_dir_rev: 'NGƯỢC CHIỀU',

    tab_cfg: 'Kịch bản & AI',
    tab_live: 'Dữ liệu thật',
    tab_ev: 'Xe ưu tiên',
    tab_cmp: 'So sánh',
    tab_real: 'Camera & Maps',
    tab_log: 'Nhật ký',

    lbl_scn: 'Kịch bản mô phỏng',
    lbl_seed: 'Seed',
    lbl_algo: 'Thuật toán nền',
    lbl_evmode: 'Lớp ưu tiên xe (EV)',
    lbl_baseline: 'So sánh với (Baseline)',
    lbl_tod: 'Đèn theo giờ thực tế',
    tod_scenario: 'Theo kịch bản',
    tod_on: 'Bật: tự chọn giờ bắt đầu',
    tod_off: 'Tắt: đèn netconvert 42/3 như v8',
    lbl_clock: 'Giờ đồng hồ',
    lbl_day: 'Loại ngày',
    day_weekday: 'Ngày thường',
    day_weekend: 'Cuối tuần',
    lbl_tscale: 'Hệ số lượng xe',

    legend_custom: 'Tuỳ chọn kịch bản tự do',
    lbl_cdur: 'Thời lượng (300–1800s)',
    lbl_cpat: 'Dạng nhu cầu',
    pat_const: 'Đều suốt kịch bản',
    pat_surge: 'Đột biến (0,5→1,5→0,5)',
    lbl_cden: 'Mật độ giao thông',
    lbl_cod: 'Cách sinh xe thường',
    od_camera: 'Theo camera thật (hiệu chỉnh theo giờ)',
    od_gmaps: 'Camera + mức tắc Google Maps (v11)',
    od_design: '14 luồng thiết kế (v6–v9)',
    od_random: 'Ngẫu nhiên điểm đi–đến',
    lbl_cmix: 'Loại xe',
    mix_hcmc: 'Xe máy + ô tô + buýt + tải (TP.HCM)',
    mix_car: 'Chỉ ô tô (v6–v9)',
    lbl_casym: 'Lệch hướng (14 luồng thiết kế)',
    asym_none: 'Cân bằng',
    asym_a: 'Trục E4a đông hơn',
    asym_b: 'Các hướng khác đông hơn',
    lbl_cnev: 'Số EV (0–20)',
    lbl_cevr: 'Tuyến EV',
    evr_preset: '6 tuyến thiết kế',
    evr_random: 'Ngẫu nhiên (≥2 đèn)',
    lbl_cevf: 'Từ giây',
    lbl_cevt: 'Đến giây',
    ph_auto: 'tự động',
    lbl_ev_types: 'Loại EV: ',

    opt_ff: 'Tua nhanh tới khi có xe ưu tiên',
    opt_pev: 'Tạm dừng khi xe ưu tiên xuất hiện',
    opt_az: 'Tự bám camera 3D khi có xe ưu tiên',
    opt_gui: 'Mở kèm cửa sổ SUMO-GUI 2D',
    lbl_speed: 'Tốc độ bước (0.5s)',
    lbl_zoom: 'Cự ly bám EV',
    zoom_near: 'Gần',
    zoom_mid: 'Vừa',
    zoom_far: 'Xa',
    btn_report: 'Xuất báo cáo HTML',

    lbl_lv_csv: 'File CSV phân tích (traffic_by_capture.csv)',
    lbl_lv_merge: 'Gộp dữ liệu cũ 17–19/11',
    lv_merge_yes: 'Có (thêm khung giờ chưa chụp lại)',
    lv_merge_no: 'Không (chỉ ảnh mới)',
    btn_lv_upd: 'Cập nhật dữ liệu thật',
    btn_lv_updating: 'Đang cập nhật…',
    btn_lv_now: 'Áp dụng Giờ hiện tại + Google Maps',
    btn_lv_rt: 'Tốc độ thật (1× = 500 ms)',

    hint_ev_click: 'Bấm vào một xe để camera 3D bám theo và hiện Làn sóng xanh AI.',
    th_veh: 'Xe',
    th_status: 'Trạng thái',
    th_next_tl: 'Đèn tới',
    th_stop: 'Dừng',
    th_dur: 'Hành trình',
    empty_ev: 'Chưa có dữ liệu. Chọn kịch bản và bấm Chạy.',

    title_cmp: 'So sánh với Baseline',
    th_metric: 'Chỉ số',
    th_live: 'Đang chạy',
    th_delta: 'Chênh',
    empty_generic: 'Chưa có dữ liệu.',
    title_chart: 'Xe thường đang dừng theo thời gian',
    chart_base: 'Baseline',
    chart_live: 'Chạy',
    cmp_none: 'chưa chọn baseline',
    cmp_same_t: 'tại cùng t mô phỏng',

    title_cam_cmp: 'So với Camera thật',
    sub_cam_cmp: '(17 vùng, từ phút 5)',
    th_cam: 'Camera',
    th_zone: 'Vùng',
    th_real: 'Thật',
    th_sim: 'Mô phỏng',
    th_diff: 'Lệch',
    row_total: 'Tổng',

    title_gm_cmp: 'So với Google Maps',
    sub_gm_cmp: '(20 đoạn, mức 1–4)',
    th_seg: 'Đoạn đường',
    th_gdiff: 'Lệch',
    row_mean: 'TB',

    log_appear: 'Xuất hiện',
    log_stop: 'Dừng',
    log_priority: 'Ưu tiên',
    log_done: 'Xong',
    log_signal: 'Đèn giờ',
    log_info: 'Hệ thống',

    mm_title: 'MINI-MAP · XE ƯU TIÊN',
    mm_close_title: 'Ẩn Mini-map',
    mm_canvas_title: 'Bấm vào xe ưu tiên để bám theo, hoặc bấm vào đường để bay camera tới',
    leg_fire: 'Cứu hỏa',
    leg_amb: 'Cứu thương',
    leg_mil: 'Quân sự',
    leg_pol: 'Công an',

    mt_waiting: 'ĐANG CHỜ XE ƯU TIÊN',
    mt_title: 'Bấm để mở bảng phân tích chi tiết',
    mt_ev: 'Xe ưu tiên',
    mt_net: 'Trung bình mạng',
    reopen_left: '⚙ Cấu hình',
    reopen_right: '📊 Phân tích',

    unit_veh: 'xe',
    unit_step: 'ms/bước',
    custom_scn_option: '★ Tự do (tuỳ chỉnh)',
    prio_prefix: 'bậc',
    ev_stopped_kpi: 'GIẢM DỪNG EV',
    ev_stopped_single: 'DỪNG EV:',
    net_speed_kpi: 'VẬN TỐC TB',
    gw_prefix: 'LÀN SÓNG XANH AI',
    no_ev_desc: ' Không có xe ưu tiên (tối ưu đèn nền).',
    fly_tl_hint: 'bấm để bay tới nút',
    cam_badge_hint: 'Bấm để xem góc nhìn Camera',
    cam_row_hint: 'Bấm để nhảy tới góc Camera này',
  },
};

export function t(key: string, lang: Lang): string {
  return DICT[lang][key] ?? DICT.en[key] ?? key;
}

export function applyStaticI18n(lang: Lang): void {
  document.documentElement.lang = lang;
  document.title = t('page_title', lang);
  document.querySelectorAll<HTMLElement>('[data-i18n]').forEach((el) => {
    const k = el.dataset.i18n!;
    el.textContent = t(k, lang);
  });
  document.querySelectorAll<HTMLElement>('[data-i18n-title]').forEach((el) => {
    const k = el.dataset.i18nTitle!;
    el.title = t(k, lang);
  });
  document.querySelectorAll<HTMLInputElement>('[data-i18n-placeholder]').forEach((el) => {
    const k = el.dataset.i18nPlaceholder!;
    el.placeholder = t(k, lang);
  });
}

const ALGO_EN: Record<string, string> = {
  fixed: 'Fixed-Time (ToD schedule if on, else netconvert)',
  act: 'Actuated Control',
  mp: 'Max-Pressure',
  rl: 'DQN (Deep Reinforcement Learning)',
};

const EVMODE_EN: Record<string, string> = {
  '0': 'Off',
  '1': 'On, v6 (estimated queue)',
  '2': 'On, v7 (per-edge measured queue)',
  '3': 'On, v10 (real camera-edge queues only)',
};

const BASELINE_EN: Record<string, string> = {
  'fixed:0': 'Fixed-Time, no EV priority (default)',
  'fixed:2': 'Fixed-Time + EV priority',
  'act:0': 'Actuated, no priority',
  'mp:0': 'Max-Pressure, no priority',
  'rl:0': 'DQN, no priority',
  none: 'No baseline comparison',
};

const METRIC_EN: Array<[string, string]> = [
  ['Xe thường đang dừng (lúc này)', 'Stopped civilian vehicles (now)'],
  ['Xe thường đang dừng (trung bình từ đầu)', 'Stopped civilian vehicles (run avg)'],
  ['Tốc độ trung bình xe thường', 'Mean civilian vehicle speed'],
  ['Xe ưu tiên: tổng giây dừng đến giờ', 'Priority EVs: total stopped time'],
  ['Xe ưu tiên đã tới đích', 'Priority EVs arrived'],
  ['Time loss trung bình xe thường (kết thúc)', 'Mean civilian time loss (final)'],
  ['Hành trình TB xe ưu tiên (kết thúc)', 'Mean EV travel time (final)'],
  ['Giây dừng TB mỗi xe ưu tiên (kết thúc)', 'Mean stopped time per EV (final)'],
  ['Số lần đổi pha do thuật toán nền', 'Base controller phase switches'],
];

export function translateAlgo(key: string, fallback: string, lang: Lang): string {
  return lang === 'en' ? ALGO_EN[key] || fallback : fallback;
}

export function translateEvMode(val: number, fallback: string, lang: Lang): string {
  return lang === 'en' ? EVMODE_EN[String(val)] || fallback : fallback;
}

export function translateBaseline(key: string, fallback: string, lang: Lang): string {
  return lang === 'en' ? BASELINE_EN[key] || fallback : fallback;
}

export function translateMetricLabel(viLabel: string, lang: Lang): string {
  if (lang === 'vi') return viLabel;
  for (const [vi, en] of METRIC_EN) {
    if (viLabel === vi) return en;
  }
  return viLabel;
}

export function translateUnit(unit: string, lang: Lang): string {
  if (lang === 'vi' || !unit) return unit;
  return unit.replace(/ xe\b/g, ' veh');
}

export function translateKind(kind: string, lang: Lang): string {
  const EN: Record<string, string> = {
    fire_truck: 'Fire Truck',
    ambulance: 'Ambulance',
    military: 'Military',
    police: 'Police',
  };
  const VI: Record<string, string> = {
    fire_truck: 'Cứu hỏa',
    ambulance: 'Cứu thương',
    military: 'Quân sự',
    police: 'Công an',
  };
  return (lang === 'en' ? EN : VI)[kind] || kind;
}

export function translatePhase(phase: string, lang: Lang): string {
  const EN: Record<string, string> = {
    idle: 'Idle',
    starting: 'Starting',
    baseline: 'Baseline',
    running: 'Running',
    paused: 'Paused',
    done: 'Done',
    stopped: 'Stopped',
    error: 'Error',
  };
  const VI: Record<string, string> = {
    idle: 'Rảnh',
    starting: 'Khởi động',
    baseline: 'Đang chạy baseline',
    running: 'Đang chạy',
    paused: 'Tạm dừng',
    done: 'Xong',
    stopped: 'Đã dừng',
    error: 'Lỗi',
  };
  return (lang === 'en' ? EN : VI)[phase] || phase;
}

export function translateStatus(status: string, lang: Lang): string {
  const EN: Record<string, string> = {
    wait: 'Waiting',
    moving: 'Moving',
    stopped: 'Stopped',
    done: 'Arrived',
  };
  const VI: Record<string, string> = {
    wait: 'Chờ',
    moving: 'Đang chạy',
    stopped: 'Đang dừng',
    done: 'Đã tới đích',
  };
  return (lang === 'en' ? EN : VI)[status] || status;
}

export function translateLogTag(tag: string, lang: Lang): string {
  const EN: Record<string, string> = {
    APPEAR: 'APPEAR',
    STOP: 'STOP',
    PRIORITY: 'PRIORITY',
    DONE: 'DONE',
    SIGNAL: 'SIGNAL',
    INFO: 'INFO',
    ERROR: 'ERROR',
  };
  const VI: Record<string, string> = {
    APPEAR: 'XUẤT HIỆN',
    STOP: 'DỪNG',
    PRIORITY: 'ƯU TIÊN',
    DONE: 'HOÀN THÀNH',
    SIGNAL: 'ĐÈN GIỜ',
    INFO: 'HỆ THỐNG',
    ERROR: 'LỖI',
  };
  return (lang === 'en' ? EN : VI)[tag] || tag;
}

export function translateLightState(ch: string, lang: Lang): string {
  const EN: Record<string, string> = { G: 'green', g: 'green', r: 'red', y: 'yellow' };
  const VI: Record<string, string> = { G: 'xanh', g: 'xanh', r: 'đỏ', y: 'vàng' };
  return (lang === 'en' ? EN : VI)[ch] || ch;
}

export function translateTodInfo(viText: string, lang: Lang): string {
  if (lang === 'vi' || !viText) return viText;
  let out = viText;
  out = out.replace(
    'Đèn theo giờ: TẮT — dùng chương trình của mạng (netconvert: 42 s xanh / 3 s vàng, chu kỳ 90 s) như bản v8.',
    'Time-of-day signals: OFF — using network fixed timings (42 s green / 3 s yellow, 90 s cycle).'
  );
  out = out.replace(/Đèn theo giờ thực tế:\s*bắt đầu\s*/g, 'ToD Signals: start ');
  out = out.replace(/ngày thường/g, 'weekday');
  out = out.replace(/cuối tuần/g, 'weekend');
  out = out.replace(/Chu kỳ/g, 'Cycle');
  out = out.replace(/trong kịch bản sẽ đổi kế hoạch lúc/g, 'plan switches at');
  out = out.replace(/Luồng xe: theo camera \+ mức tắc Google Maps/g, 'Traffic flow: street cameras + Google Maps congestion');
  out = out.replace(/Luồng xe: theo camera thật/g, 'Traffic flow: calibrated from real street cameras');
  out = out.replace(/Luồng xe: 14 luồng thiết kế \(như v6–v9\)/g, 'Traffic flow: 14 designed flows (v6–v9)');
  out = out.replace(/Luồng xe: ngẫu nhiên điểm đi–đến/g, 'Traffic flow: random OD pairs');
  out = out.replace(/xe máy \+ ô tô \+ buýt \+ xe tải nhỏ \(tỉ lệ camera\)/g, 'motorbikes + cars + buses + vans (camera mix)');
  out = out.replace(/chỉ ô tô/g, 'cars only');
  out = out.replace(/mức hiệu chuẩn/g, 'calibrated level');
  out = out.replace(/mức đo được/g, 'measured level');
  out = out.replace(/đã hiệu chỉnh/g, 'calibrated');
  return out;
}
