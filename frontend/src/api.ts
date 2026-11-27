export type SceneS2 = { year: number; datetime: string; items: string; cloud_left: number }
export type SceneLS = { year: number; date: string; platform: string; item_id: string; reliable: number }
export type Meta = {
  s2: SceneS2[]
  landsat: SceneLS[]
  bounds: [number, number, number, number]
  layers: string[]
  watershed_area_km2: number
  n_glaciers: number
  n_glaciers_ws: number
}
export type SeriesRow = {
  year: number
  source: 'S2-UNet' | 'Landsat-NDSI'
  area_km2: number
  area_min_km2: number | null
  area_max_km2: number | null
  nodata_frac: number
  reliable: boolean
  date?: string
  platform?: string
}
export type ChangeRow = {
  rgi_id: string
  glac_name: string | null
  a1: number
  a2: number
  dA: number | null
  dA_pct: number | null
  status: string
  uncertainty?: number
  rgi_area: number
  in_ws: number
}
export type Change = {
  y1: number
  y2: number
  n: number
  n_compared: number
  area1: number
  area2: number
  dA: number
  dA_pct: number | null
  status_counts: Record<string, number>
  rows: ChangeRow[]
}
export type Lake = {
  lake_id: string
  first_year: number
  last_year: number
  area_first: number | null
  area_last: number | null
  dA_km2: number | null
  dA_pct: number | null
  years_detected: number
  status: string
  elev_m: number
  reliable: number
  lon: number
  lat: number
}

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`${r.status} ${url}`)
  return r.json()
}

export const api = {
  meta: () => get<Meta>('/api/meta'),
  total: (scope = 'ws') => get<{ series: SeriesRow[]; rgi2002_km2: number }>(`/api/series/total?scope=${scope}`),
  change: (y1: number, y2: number, scope = 'ws') => get<Change>(`/api/change?y1=${y1}&y2=${y2}&scope=${scope}`),
  glacier: (id: string) => get<{ glacier: Record<string, unknown>; series: SeriesRow[] }>(`/api/glacier/${id}`),
  lakes: () => get<Lake[]>('/api/lakes'),
  lake: (id: string) => get<{ lake: Lake; series: { year: number; area_km2: number | null; observed: number }[] }>(`/api/lake/${id}`),
  experiments: () => get<Record<string, any>>('/api/experiments'),
  sources: () => get<any[]>('/api/sources'),
}

export const fmt = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : v.toLocaleString('ru-RU', { maximumFractionDigits: d, minimumFractionDigits: d })
