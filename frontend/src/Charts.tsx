import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis,
} from 'recharts'
import { SeriesRow, fmt } from './api'

type Pt = {
  year: number
  s2?: number | null
  s2band?: [number, number] | null
  ls?: number | null
  lsUnrel?: number | null
}

export function toPoints(rows: SeriesRow[]): Pt[] {
  const m = new Map<number, Pt>()
  for (const r of rows) {
    const p = m.get(r.year) ?? { year: r.year }
    if (r.source === 'S2-UNet') {
      if (r.nodata_frac < 0.05) {
        p.s2 = r.area_km2
        p.s2band = r.area_min_km2 != null && r.area_max_km2 != null ? [r.area_min_km2, r.area_max_km2] : null
      }
    } else {
      const reliable = r.reliable ?? r.nodata_frac < 0.05
      if (reliable) p.ls = r.area_km2
      else p.lsUnrel = r.area_km2
    }
    m.set(r.year, p)
  }
  return [...m.values()].sort((a, b) => a.year - b.year)
}

export function AreaChart({ rows, rgi, height = 300 }: { rows: SeriesRow[]; rgi?: number | null; height?: number }) {
  const data = toPoints(rows)
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 10, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
        <XAxis dataKey="year" type="number" domain={['dataMin', 'dataMax']} tickCount={10} allowDecimals={false} stroke="var(--muted)" fontSize={12} />
        <YAxis stroke="var(--muted)" fontSize={12} width={52} domain={['auto', 'auto']} tickFormatter={(v) => fmt(v, 1)} />
        <Tooltip
          contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)', fontSize: 12 }}
          formatter={(v: any, n: string) => [Array.isArray(v) ? `${fmt(v[0])} – ${fmt(v[1])}` : fmt(v), n]}
          labelFormatter={(l) => `Год ${l}`}
        />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area dataKey="s2band" name="S2 U-Net: чувствительность ±1 пикс." fill="#00b4d8" fillOpacity={0.2} stroke="none" connectNulls isAnimationActive={false} />
        <Line dataKey="s2" name="Sentinel-2, U-Net (10 м)" stroke="#0077b6" strokeWidth={2.5} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
        <Line dataKey="ls" name="Landsat, NDSI (30 м)" stroke="#e76f51" strokeWidth={1.5} dot={{ r: 2.5 }} connectNulls isAnimationActive={false} />
        <Scatter dataKey="lsUnrel" name="Landsat: ненадёжный год (облака/снег)" fill="#bbb" isAnimationActive={false} />
        {rgi ? <ReferenceLine y={rgi} stroke="#999" strokeDasharray="5 4" label={{ value: `RGI 7 (2002): ${fmt(rgi, 1)}`, fontSize: 11, fill: 'var(--muted)', position: 'insideTopRight' }} /> : null}
      </ComposedChart>
    </ResponsiveContainer>
  )
}

export function SimpleSeries({ data, height = 180, name }: { data: { year: number; v: number | null }[]; height?: number; name: string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
        <XAxis dataKey="year" stroke="var(--muted)" fontSize={12} />
        <YAxis stroke="var(--muted)" fontSize={12} width={52} tickFormatter={(v) => fmt(v, 3)} />
        <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)', fontSize: 12 }} formatter={(v: any) => [v == null ? 'нет данных' : fmt(v, 4) + ' км²', name]} />
        <Line dataKey="v" name={name} stroke="#0a84ff" strokeWidth={2} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}
