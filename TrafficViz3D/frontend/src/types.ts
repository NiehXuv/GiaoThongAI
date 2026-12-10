export type Point2D = [number, number];

export interface LaneData {
  id: string;
  index: number;
  width: number;
  length: number;
  speed: number;
  shape: Point2D[];
}

export interface EdgeData {
  id: string;
  from: string;
  to: string;
  speed: number;
  length: number;
  numLanes: number;
  width: number;
  center: Point2D[];
  lanes: LaneData[];
  opposite: string | null;
  dirs: string[];
}

export interface JunctionData {
  id: string;
  type: string;
  pos: Point2D;
  shape: Point2D[];
  name: string;
  incEdges: string[];
}

export interface TLApproach {
  fromEdge: string;
  stopPos: Point2D;
  dirVec: Point2D;
  laneCount: number;
  width: number;
  linkIndices: number[];
  dirs: string[];
}

export interface TrafficLightData {
  id: string;
  name: string;
  pos: Point2D;
  approaches: TLApproach[];
}

export interface CameraZoneData {
  camera: string;
  cameraId: string;
  zone: string;
  role: string;
  edge: string;
  width: number;
  polyline: Point2D[];
  center: Point2D;
}

export interface GmapsSegmentPoly {
  edge: string;
  width: number;
  polyline: Point2D[];
}

export interface GmapsSegmentData {
  name: string;
  street: string;
  direction: string;
  polylines: GmapsSegmentPoly[];
}

export interface NetworkData {
  bounds: {
    cx: number;
    cy: number;
    width: number;
    height: number;
    minX: number;
    maxX: number;
    minZ: number;
    maxZ: number;
  };
  edges: EdgeData[];
  internalLanes: Record<string, Point2D[]>;
  connections: Record<string, string>;
  junctions: JunctionData[];
  trafficLights: TrafficLightData[];
  cameraZones: CameraZoneData[];
  gmapsSegments: GmapsSegmentData[];
}

export type VehTuple = [
  id: string,
  typeIdx: number,
  x: number,
  z: number,
  angle: number,
  speed: number
];

export interface EvFrameItem {
  id: string;
  kind: string;
  prio: number;
  x: number;
  z: number;
  angle: number;
  speed: number;
  edge: string;
  routeIndex: number;
  route: string[];
  nextTl: string | null;
  nextDist: number | null;
  nextState: string | null;
}

export interface TlReqInfo {
  veh: string;
  kind: string;
  prio: number;
  eta: number;
  q: number;
  served: boolean;
}

export interface TlFrameState {
  state: string;
  mode: string;
  reqs: TlReqInfo[];
}

export interface StreamFrame {
  type: 'frame';
  t: number;
  step: number;
  delay_ms: number;
  clock: string | null;
  day: string | null;
  phase: string;
  vehs: VehTuple[];
  evs: EvFrameItem[];
  tls: Record<string, TlFrameState>;
  edgeLoad: Record<string, number> | null;
}

export interface StreamStatus {
  type: 'status';
  phase: string;
  t: number;
  error?: string | null;
}

export interface ScenarioItem {
  name: string;
  desc: string;
  end: number;
  evs: Array<{ kind: string; kind_vi: string; at: string; t: number }>;
  random_evs: number;
  clock?: string | null;
  day?: string;
  od_mode?: string;
  mix?: string;
  custom?: boolean;
}

export interface ScenariosMeta {
  scenarios: ScenarioItem[];
  algos: Array<[string, string]>;
  evmodes: Array<[number, string]>;
  baselines: Array<[string, string]>;
  custom_defaults: Record<string, unknown>;
  kinds: Array<[string, string]>;
}

export interface EvSnapshotRow {
  id: string;
  kind: string;
  kind_vi: string;
  prio: number;
  status: 'wait' | 'moving' | 'stopped' | 'done';
  first: number | null;
  plan_first?: number | null;
  edge: string | null;
  lon?: number | null;
  lat?: number | null;
  speed?: number | null;
  next_tl?: string | null;
  next_dist?: number | null;
  next_state?: string | null;
  stop_live: number | null;
  stop_base_now?: number | null;
  stop_base_final?: number | null;
  dur_live: number | null;
  dur_base?: number | null;
}

export interface MetricRow {
  label: string;
  base: number | null;
  live: number | null;
  delta?: number | null;
  better: 'lower' | 'higher' | null;
  unit: string;
}

export interface CameraCompareRow {
  camera: string;
  zone: string;
  role: string;
  real: number;
  sim: number;
}

export interface GmapsCompareRow {
  segment: string;
  street: string;
  direction?: string;
  target?: number;
  sim: number;
  veh_per_km: number;
  pcu_per_km: number;
}

export interface LogEntry {
  i: number;
  t: number;
  tag: string;
  text: string;
  vid: string | null;
}

export interface SessionSnapshot {
  phase: string;
  error?: string | null;
  t: number;
  end: number;
  paused: boolean;
  gui: boolean;
  clock: string | null;
  day: string | null;
  params: Record<string, any>;
  delay_ms: number;
  opts: { ff: boolean; pause_on_ev: boolean; autozoom: boolean };
  zoom: string;
  focused: string | null;
  ev: EvSnapshotRow[];
  metrics: MetricRow[];
  live_series: Array<[number, number]>;
  base_series: Array<[number, number]>;
  ev_marks: Array<{ t: number; kind: string; id: string }>;
  camera?: {
    period: string;
    day: string;
    total_real: number;
    total_sim: number;
    within_50pct: number;
    n: number;
    rows: CameraCompareRow[];
  } | null;
  gmaps?: {
    day: string;
    period: string;
    err: number | null;
    within_05: number;
    n: number;
    mean_target?: number | null;
    mean_sim?: number | null;
    rows: GmapsCompareRow[];
  } | null;
  logs: LogEntry[];
  log_total: number;
}

export interface LiveStatus {
  csv: string;
  merge_old: boolean;
  exists: boolean;
  now: string;
  day: string;
  period: string;
  period_vi: string;
  running: boolean;
  log: string[];
  last?: { ok: boolean; at: string; day: string; period: string } | null;
  n_images?: number;
  n_frames?: number;
  latest?: string;
  age_min?: number;
  frames_now?: number;
  csv_error?: string;
  targets_now: number;
  calibrated_now: boolean;
  calib_time?: string | null;
  error?: string;
}
