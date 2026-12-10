import type { LiveStatus, NetworkData, ScenariosMeta, SessionSnapshot } from './types';

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} on ${url}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getNetwork: () => fetchJson<NetworkData>('/api/network'),
  getScenarios: () => fetchJson<ScenariosMeta>('/api/scenarios'),
  getTod: (q: URLSearchParams) => fetchJson<{ text: string }>(`/api/tod?${q.toString()}`),
  getLive: () => fetchJson<LiveStatus>('/api/live'),
  getState: (since = 0) => fetchJson<SessionSnapshot>(`/api/state?since=${since}`),
  start: (payload: Record<string, unknown>) =>
    fetchJson<{ ok: boolean; error?: string }>('/api/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  cmd: (payload: Record<string, unknown>) =>
    fetchJson<{ ok: boolean }>('/api/cmd', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  setLiveConfig: (payload: Record<string, unknown>) =>
    fetchJson<{ ok: boolean }>('/api/live/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  triggerLiveUpdate: () =>
    fetchJson<{ ok: boolean; error?: string }>('/api/live/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    }),
};
