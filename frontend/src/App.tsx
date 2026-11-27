import { useEffect, useMemo, useState } from 'react'
import './App.css'
import { api, Change, fmt, Lake, Meta, SeriesRow } from './api'
import MapView, { Side } from './MapView'
import { AreaChart, SimpleSeries } from './Charts'

type Tab = 'map' | 'dyn' | 'lakes' | 'model' | 'data'

export default function App() {
  const [tab, setTab] = useState<Tab>('map')
  const [meta, setMeta] = useState<Meta | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    api.meta().then(setMeta).catch((e) => setErr(String(e)))
  }, [])
  if (err) return <div className="center">Не удалось загрузить данные API: {err}. Запущен ли бэкенд?</div>
  if (!meta) return <div className="center">Загрузка…</div>
  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">❄</span>
          <div>
            <b>GlacierWatch · Хоргос</b>
            <small>мониторинг ледников бассейна р. Хоргос по спутниковым данным</small>
          </div>
        </div>
        <nav>
          {([
            ['map', 'Карта'],
            ['dyn', 'Динамика'],
            ['lakes', 'Озёра'],
            ['model', 'Модель'],
            ['data', 'Данные и ограничения'],
          ] as [Tab, string][]).map(([k, l]) => (
            <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
              {l}
            </button>
          ))}
        </nav>
      </header>
      <main>
        {tab === 'map' && <MapTab meta={meta} />}
        {tab === 'dyn' && <DynTab meta={meta} />}
        {tab === 'lakes' && <LakesTab />}
        {tab === 'model' && <ModelTab />}
        {tab === 'data' && <DataTab meta={meta} />}
      </main>
    </div>
  )
}

// ---------------------------------------------------------------- КАРТА
function MapTab({ meta }: { meta: Meta }) {
  const s2years = meta.s2.map((s) => s.year)
  const lsyears = meta.landsat.map((s) => s.year)
  const has = (l: string) => meta.layers.includes(l)
  const [left, setLeft] = useState<Side>({ imagery: `s2rgb_${s2years[0]}`, year: s2years[0] })
  const [right, setRight] = useState<Side>({ imagery: `s2rgb_${s2years[s2years.length - 1]}`, year: s2years[s2years.length - 1] })
  const [swipe, setSwipe] = useState(false)
  const [t3d, setT3d] = useState(false)
  const [showProb, setShowProb] = useState(false)
  const [showModel, setShowModel] = useState(true)
  const [showRgi, setShowRgi] = useState(true)
  const [showWs, setShowWs] = useState(true)
  const [showLakes, setShowLakes] = useState(true)
  const [showHs, setShowHs] = useState(false)
  const [byChange, setByChange] = useState(true)
  const [glaciers, setGlaciers] = useState<GeoJSON.FeatureCollection | null>(null)
  const [sel, setSel] = useState<string | null>(null)
  const [lakeSel, setLakeSel] = useState<string | null>(null)
  const y1 = left.year,
    y2 = right.year
  useEffect(() => {
    fetch(`/api/glaciers?y1=${Math.min(y1, y2)}&y2=${Math.max(y1, y2)}&scope=all`).then((r) => r.json()).then(setGlaciers)
  }, [y1, y2])

  return (
    <div className="maptab">
      <aside className="side">
        <section>
          <h4>{swipe ? 'Левая сторона' : 'Снимок'}</h4>
          <SidePicker side={left} set={setLeft} s2years={s2years} lsyears={lsyears} has={has} />
        </section>
        <label className="row">
          <input type="checkbox" checked={swipe} onChange={(e) => setSwipe(e.target.checked)} /> Сравнение дат (шторка)
        </label>
        {swipe && (
          <section>
            <h4>Правая сторона</h4>
            <SidePicker side={right} set={setRight} s2years={s2years} lsyears={lsyears} has={has} />
          </section>
        )}
        <section>
          <h4>Слои</h4>
          <label className="row"><input type="checkbox" checked={showModel} onChange={(e) => setShowModel(e.target.checked)} /> <i className="sw" style={{ background: '#00e5ff' }} /> Контуры модели (U-Net) за год</label>
          <label className="row"><input type="checkbox" checked={showProb} onChange={(e) => setShowProb(e.target.checked)} /> Вероятность льда (U-Net)</label>
          <label className="row"><input type="checkbox" checked={showRgi} onChange={(e) => setShowRgi(e.target.checked)} /> <i className="sw" style={{ background: '#ffd60a' }} /> Каталог RGI 7 (контуры 2002 г.)</label>
          <label className="row sub"><input type="checkbox" checked={byChange} onChange={(e) => setByChange(e.target.checked)} disabled={!showRgi} /> раскрасить по изменению площади {Math.min(y1, y2)}→{Math.max(y1, y2)}</label>
          <label className="row"><input type="checkbox" checked={showLakes} onChange={(e) => setShowLakes(e.target.checked)} /> <i className="sw" style={{ background: '#0a84ff' }} /> Озёра (NDWI)</label>
          <label className="row"><input type="checkbox" checked={showWs} onChange={(e) => setShowWs(e.target.checked)} /> <i className="sw" style={{ background: '#ff3b30' }} /> Водосбор (KML преподавателя)</label>
          <label className="row"><input type="checkbox" checked={showHs} onChange={(e) => setShowHs(e.target.checked)} /> Отмывка рельефа (Copernicus DEM)</label>
          <label className="row"><input type="checkbox" checked={t3d} onChange={(e) => setT3d(e.target.checked)} /> <b>3D-рельеф</b></label>
          {t3d && <p className="hint">Правая кнопка мыши / Ctrl + перетаскивание — наклон и поворот.</p>}
        </section>
        {byChange && showRgi && (
          <section className="legend">
            <h4>Изменение площади, %</h4>
            <div className="ramp" />
            <div className="ramp-l"><span>−40</span><span>−20</span><span>−5</span><span>0</span><span>+5</span><span>+20</span></div>
            <p className="hint">Серый — нет данных (облака) или лёд не обнаружен. Изменения в пределах погрешности ±1 пикс. помечаются «неубедительно».</p>
          </section>
        )}
      </aside>
      <div className="mapcol">
        <MapView
          left={left}
          right={right}
          swipe={swipe}
          terrain3d={t3d}
          showProb={showProb}
          showModel={showModel}
          showRgi={showRgi}
          showWatershed={showWs}
          showLakes={showLakes}
          showHillshade={showHs}
          colorByChange={byChange}
          glaciers={glaciers}
          bounds={meta.bounds}
          hasProb={(y) => has(`prob_${y}`)}
          selected={sel}
          onGlacierClick={(id) => {
            setLakeSel(null)
            setSel(id)
          }}
          onLakeClick={(id) => {
            setSel(null)
            setLakeSel(id)
          }}
        />
        {sel && <GlacierCard id={sel} y1={Math.min(y1, y2)} y2={Math.max(y1, y2)} onClose={() => setSel(null)} />}
        {lakeSel && <LakeCard id={lakeSel} onClose={() => setLakeSel(null)} />}
      </div>
    </div>
  )
}

function SidePicker({ side, set, s2years, lsyears, has }: { side: Side; set: (s: Side) => void; s2years: number[]; lsyears: number[]; has: (l: string) => boolean }) {
  const [kind, y] = side.imagery ? side.imagery.split('_') : ['none', String(side.year)]
  const years = kind === 'lsrgb' ? lsyears : s2years
  const change = (k: string, yy: number) => {
    const modelYear = s2years.includes(yy) ? yy : s2years.reduce((a, b) => (Math.abs(b - yy) < Math.abs(a - yy) ? b : a))
    set({ imagery: k === 'none' ? '' : `${k}_${yy}`, year: modelYear })
  }
  return (
    <div className="picker">
      <select value={kind} onChange={(e) => {
        const k = e.target.value
        const ys = k === 'lsrgb' ? lsyears : s2years
        change(k, ys.includes(Number(y)) ? Number(y) : ys[ys.length - 1])
      }}>
        <option value="s2rgb">Sentinel-2, естественные цвета</option>
        <option value="s2swir">Sentinel-2, SWIR/NIR/R (лёд — голубой)</option>
        <option value="lsrgb">Landsat 5/7/8/9, естеств. цвета</option>
        <option value="none">Без снимка (подложка OSM)</option>
      </select>
      <div className="years">
        {(kind === 'none' ? s2years : years).map((yy) => (
          <button key={yy} className={Number(y) === yy || (kind === 'none' && side.year === yy) ? 'on' : ''}
            disabled={kind !== 'none' && !has(`${kind}_${yy}`)}
            onClick={() => change(kind, yy)}>{yy}</button>
        ))}
      </div>
      {kind === 'lsrgb' && <p className="hint">Контуры модели показываются для ближайшего года Sentinel-2 ({side.year}).</p>}
    </div>
  )
}

function GlacierCard({ id, y1, y2, onClose }: { id: string; y1: number; y2: number; onClose: () => void }) {
  const [d, setD] = useState<{ glacier: any; series: SeriesRow[] } | null>(null)
  useEffect(() => {
    setD(null)
    api.glacier(id).then(setD)
  }, [id])
  if (!d) return <div className="card float">Загрузка…</div>
  const g = d.glacier
  const s2 = d.series.filter((s) => s.source === 'S2-UNet')
  const a = s2.find((s) => s.year === y1),
    b = s2.find((s) => s.year === y2)
  const ok = a && b && a.nodata_frac < 0.05 && b.nodata_frac < 0.05
  const dA = ok ? b!.area_km2 - a!.area_km2 : null
  const unc = ok ? ((a!.area_max_km2! - a!.area_min_km2!) + (b!.area_max_km2! - b!.area_min_km2!)) / 4 : null
  return (
    <div className="card float">
      <button className="x" onClick={onClose}>×</button>
      <h3>{g.glac_name || 'Ледник без названия'}</h3>
      <div className="muted small">{g.rgi_id} · GLIMS {g.glims_id} {g.in_ws ? '· в водосборе' : '· вне водосбора KML'}</div>
      <div className="kv">
        <div><span>Площадь RGI 7 (2002)</span><b>{fmt(g.area_km2, 3)} км²</b></div>
        <div><span>Высоты</span><b>{fmt(g.zmin_m, 0)}–{fmt(g.zmax_m, 0)} м</b></div>
        <div><span>Уклон / экспозиция</span><b>{fmt(g.slope_deg, 0)}° / {fmt(g.aspect_deg, 0)}°</b></div>
        <div><span>Площадь {y1} (U-Net)</span><b>{a && a.nodata_frac < 0.05 ? fmt(a.area_km2, 3) + ' км²' : 'нет данных'}</b></div>
        <div><span>Площадь {y2} (U-Net)</span><b>{b && b.nodata_frac < 0.05 ? fmt(b.area_km2, 3) + ' км²' : 'нет данных'}</b></div>
        <div><span>ΔA {y1}→{y2}</span><b className={dA != null && unc != null && Math.abs(dA) > unc ? (dA < 0 ? 'neg' : 'pos') : ''}>
          {dA == null ? '—' : `${dA > 0 ? '+' : ''}${fmt(dA, 3)} км² (${a!.area_km2 > 0 ? fmt((100 * dA) / a!.area_km2, 1) + '%' : 'н/д'})`}
        </b></div>
        {unc != null && <div><span>Чувствительность ±1 пикс.</span><b>±{fmt(unc, 3)} км²</b></div>}
      </div>
      <AreaChart rows={d.series} rgi={g.area_km2} height={220} />
      <p className="hint">Изменение площади ≠ изменение массы/объёма. Ряд Landsat (NDSI) не учитывает обломочный лёд и систематически ниже.</p>
    </div>
  )
}

function LakeCard({ id, onClose }: { id: string; onClose: () => void }) {
  const [d, setD] = useState<Awaited<ReturnType<typeof api.lake>> | null>(null)
  useEffect(() => {
    api.lake(id).then(setD)
  }, [id])
  if (!d) return <div className="card float">Загрузка…</div>
  return (
    <div className="card float">
      <button className="x" onClick={onClose}>×</button>
      <h3>Озеро {d.lake.lake_id}</h3>
      <div className="kv">
        <div><span>Высота</span><b>{fmt(d.lake.elev_m, 0)} м</b></div>
        <div><span>Статус</span><b>{d.lake.status}</b></div>
        <div><span>Площадь {d.lake.first_year} → {d.lake.last_year}</span><b>{fmt(d.lake.area_first, 4)} → {fmt(d.lake.area_last, 4)} км²</b></div>
        <div><span>Обнаружено лет</span><b>{d.lake.years_detected}</b></div>
      </div>
      <SimpleSeries data={d.series.map((s) => ({ year: s.year, v: s.observed ? s.area_km2 : null }))} name="Площадь" />
      <p className="hint">Автоматическое выделение по NDWI, не проверено специалистом. Изменение площади не говорит о вероятности прорыва.</p>
    </div>
  )
}

// ---------------------------------------------------------------- ДИНАМИКА
function DynTab({ meta }: { meta: Meta }) {
  const s2years = meta.s2.map((s) => s.year)
  const [scope, setScope] = useState<'ws' | 'all'>('ws')
  const [tot, setTot] = useState<{ series: SeriesRow[]; rgi2002_km2: number } | null>(null)
  const [y1, setY1] = useState(s2years[0])
  const [y2, setY2] = useState(s2years[s2years.length - 1])
  const [ch, setCh] = useState<Change | null>(null)
  const [sortKey, setSortKey] = useState<'dA' | 'dA_pct' | 'a1'>('dA')
  useEffect(() => {
    api.total(scope).then(setTot)
  }, [scope])
  useEffect(() => {
    api.change(y1, y2, scope).then(setCh)
  }, [y1, y2, scope])
  const rows = useMemo(() => {
    if (!ch) return []
    return [...ch.rows].sort((a, b) => ((a[sortKey] ?? 1e9) as number) - ((b[sortKey] ?? 1e9) as number))
  }, [ch, sortKey])
  const s2 = tot?.series.filter((r) => r.source === 'S2-UNet' && r.reliable) ?? []
  const ls = tot?.series.filter((r) => r.source === 'Landsat-NDSI' && r.reliable) ?? []
  const trend = (pts: SeriesRow[]) => {
    if (pts.length < 3) return null
    const xs = pts.map((p) => p.year),
      ys = pts.map((p) => p.area_km2)
    const mx = xs.reduce((a, b) => a + b) / xs.length,
      my = ys.reduce((a, b) => a + b) / ys.length
    const k = xs.reduce((s, x, i) => s + (x - mx) * (ys[i] - my), 0) / xs.reduce((s, x) => s + (x - mx) ** 2, 0)
    return { k, pct: (100 * k) / my, n: pts.length, from: xs[0], to: xs[xs.length - 1] }
  }
  const t2 = trend(s2),
    tl = trend(ls)
  return (
    <div className="page">
      <div className="toolbar">
        <span>Территория:</span>
        <button className={scope === 'ws' ? 'on' : ''} onClick={() => setScope('ws')}>водосбор (KML), {meta.n_glaciers_ws} ледн.</button>
        <button className={scope === 'all' ? 'on' : ''} onClick={() => setScope('all')}>рамка анализа, {meta.n_glaciers} ледн.</button>
      </div>
      <div className="grid2">
        <div className="card">
          <h3>Суммарная площадь ледников, км²</h3>
          {tot && <AreaChart rows={tot.series} rgi={tot.rgi2002_km2} height={340} />}
          <p className="hint">Показаны только годы с облачностью над ледниками &lt; 5%. Серые точки Landsat — годы с облаками или сезонным снегом (не сравнивать).</p>
        </div>
        <div className="card">
          <h3>Линейный тренд (иллюстрация, не модель)</h3>
          <div className="kv">
            <div><span>Sentinel-2 U-Net</span><b>{t2 ? `${fmt(t2.k, 2)} км²/год (${fmt(t2.pct, 2)}%/год), ${t2.from}–${t2.to}, n=${t2.n}` : '—'}</b></div>
            <div><span>Landsat NDSI</span><b>{tl ? `${fmt(tl.k, 2)} км²/год (${fmt(tl.pct, 2)}%/год), ${tl.from}–${tl.to}, n=${tl.n}` : '—'}</b></div>
            <div><span>RGI 7 (2002)</span><b>{fmt(tot?.rgi2002_km2, 1)} км²</b></div>
          </div>
          <p className="hint">Коэффициент наклона описывает ряд площадей, а не климатическую причину. Межгодовой разброс заметно зависит от остаточного сезонного снега на дату снимка.</p>
          <h3 style={{ marginTop: 18 }}>Сравнение двух лет</h3>
          <div className="toolbar">
            <select value={y1} onChange={(e) => setY1(Number(e.target.value))}>{s2years.map((y) => <option key={y}>{y}</option>)}</select>
            →
            <select value={y2} onChange={(e) => setY2(Number(e.target.value))}>{s2years.map((y) => <option key={y}>{y}</option>)}</select>
          </div>
          {ch && (
            <div className="kv">
              <div><span>Сопоставлено ледников</span><b>{ch.n_compared} из {ch.n}</b></div>
              <div><span>Площадь {y1} → {y2}</span><b>{fmt(ch.area1, 2)} → {fmt(ch.area2, 2)} км²</b></div>
              <div><span>ΔA</span><b className={ch.dA < 0 ? 'neg' : 'pos'}>{fmt(ch.dA, 2)} км² ({fmt(ch.dA_pct, 1)}%)</b></div>
              {Object.entries(ch.status_counts).map(([k, v]) => <div key={k}><span>{k}</span><b>{v}</b></div>)}
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <h3>Ледники: изменение {y1}→{y2}</h3>
        <div className="toolbar">
          сортировка:
          <button className={sortKey === 'dA' ? 'on' : ''} onClick={() => setSortKey('dA')}>ΔA, км²</button>
          <button className={sortKey === 'dA_pct' ? 'on' : ''} onClick={() => setSortKey('dA_pct')}>ΔA, %</button>
        </div>
        <div className="tablewrap">
          <table>
            <thead><tr><th>RGI ID</th><th>Название</th><th>RGI 2002, км²</th><th>{y1}, км²</th><th>{y2}, км²</th><th>ΔA, км²</th><th>ΔA, %</th><th>±, км²</th><th>Оценка</th></tr></thead>
            <tbody>
              {rows.slice(0, 300).map((r) => (
                <tr key={r.rgi_id}>
                  <td className="mono">{r.rgi_id.replace('RGI2000-v7.0-G-', '')}</td>
                  <td>{r.glac_name || '—'}</td>
                  <td>{fmt(r.rgi_area, 3)}</td>
                  <td>{fmt(r.a1, 3)}</td>
                  <td>{fmt(r.a2, 3)}</td>
                  <td className={r.dA != null && r.dA < 0 ? 'neg' : ''}>{fmt(r.dA, 3)}</td>
                  <td>{fmt(r.dA_pct, 1)}</td>
                  <td>{fmt(r.uncertainty, 3)}</td>
                  <td>{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- ОЗЁРА
function LakesTab() {
  const [lakes, setLakes] = useState<Lake[] | null>(null)
  const [sel, setSel] = useState<string | null>(null)
  const [onlyRel, setOnlyRel] = useState(true)
  useEffect(() => {
    api.lakes().then(setLakes)
  }, [])
  if (!lakes) return <div className="page">Загрузка…</div>
  const list = lakes.filter((l) => !onlyRel || l.reliable)
  return (
    <div className="page grid2">
      <div className="card">
        <h3>Высокогорные озёра (выше 2800 м), автоматическое выделение по NDWI</h3>
        <label className="row"><input type="checkbox" checked={onlyRel} onChange={(e) => setOnlyRel(e.target.checked)} /> только обнаруженные ≥ 2 лет ({lakes.filter((l) => l.reliable).length} из {lakes.length})</label>
        <div className="tablewrap">
          <table>
            <thead><tr><th>ID</th><th>Высота, м</th><th>Площадь первая, км²</th><th>последняя, км²</th><th>ΔA, %</th><th>Лет</th><th>Статус</th></tr></thead>
            <tbody>
              {list.map((l) => (
                <tr key={l.lake_id} className={sel === l.lake_id ? 'sel' : ''} onClick={() => setSel(l.lake_id)}>
                  <td className="mono">{l.lake_id}</td><td>{fmt(l.elev_m, 0)}</td><td>{fmt(l.area_first, 4)} ({l.first_year})</td>
                  <td>{fmt(l.area_last, 4)} ({l.last_year})</td><td>{fmt(l.dA_pct, 0)}</td><td>{l.years_detected}</td><td>{l.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div>{sel ? <LakeCard id={sel} onClose={() => setSel(null)} /> : <div className="card"><p className="muted">Выберите озеро в таблице.</p>
        <p className="hint">Статус описывает наблюдаемое изменение площади водной поверхности. Он не является оценкой опасности прорыва; известные изменения (например, искусственное понижение уровня озёр) нужно сверять с данными служб.</p></div>}</div>
    </div>
  )
}

// ---------------------------------------------------------------- МОДЕЛЬ
const MODEL_NAMES: Record<string, string> = {
  ndsi: 'Порог NDSI (базовый)',
  rf: 'Random Forest (пиксельный)',
  unet_opt: 'U-Net ResNet-34, только оптика',
  unet_dem: 'U-Net ResNet-34, оптика + рельеф',
}
const TEST_NAMES: Record<string, string> = {
  val: 'валидация',
  spatial_test: 'тест: новые ледники',
  temporal_test: 'тест: будущие годы',
  spatiotemporal_test: 'тест: новые ледники и годы',
}

function ModelTab() {
  const [e, setE] = useState<Record<string, any> | null>(null)
  useEffect(() => {
    api.experiments().then(setE)
  }, [])
  if (!e) return <div className="page">Загрузка…</div>
  const tests = ['spatial_test', 'temporal_test', 'spatiotemporal_test', 'val']
  return (
    <div className="page">
      <div className="card">
        <h3>Сравнение методов сегментации ледников (IoU, 95% ДИ бутстреп по пространственным блокам)</h3>
        <div className="tablewrap">
          <table>
            <thead><tr><th>Метод</th>{tests.map((t) => <th key={t}>{TEST_NAMES[t]}</th>)}<th>Dice / P / R (новые ледники)</th></tr></thead>
            <tbody>
              {Object.entries(e).map(([k, v]) => (
                <tr key={k}>
                  <td><b>{MODEL_NAMES[k] ?? k}</b></td>
                  {tests.map((t) => {
                    const m = v.metrics?.[t]
                    return <td key={t}>{m ? `${fmt(m.IoU, 3)} [${fmt(m.IoU_CI95[0], 3)}–${fmt(m.IoU_CI95[1], 3)}]` : '—'}</td>
                  })}
                  <td>{v.metrics?.spatial_test ? `${fmt(v.metrics.spatial_test.Dice, 3)} / ${fmt(v.metrics.spatial_test.precision, 3)} / ${fmt(v.metrics.spatial_test.recall, 3)}` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint">
          Эталон — слабые метки (RGI 7 2002 г. ∩ спектральные признаки льда, спорные пиксели исключены), а не независимая экспертная разметка.
          Поэтому метрики показывают согласие с этими метками на новых территориях/годах; методы, построенные на тех же правилах (NDSI), имеют преимущество.
          Подробности — docs/experiments.md.
        </p>
      </div>
      <div className="grid2">
        {['unet_dem', 'unet_opt'].filter((k) => e[k]).map((k) => (
          <div className="card" key={k}>
            <h3>{MODEL_NAMES[k]}: обучение</h3>
            <div className="kv">
              <div><span>Входных каналов</span><b>{e[k].in_channels}</b></div>
              <div><span>Энкодер</span><b>{e[k].encoder}</b></div>
              <div><span>Лучшая эпоха / всего</span><b>{e[k].best_epoch + 1} / {e[k].epochs}</b></div>
              <div><span>Порог вероятности (по валидации)</span><b>{e[k].threshold}</b></div>
              <div><span>Время</span><b>{fmt(e[k].seconds / 60, 1)} мин</b></div>
            </div>
            <SimpleSeries data={(e[k].history ?? []).map((h: any) => ({ year: h.epoch + 1, v: h.val_IoU }))} name="IoU на валидации" />
          </div>
        ))}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- ДАННЫЕ
function DataTab({ meta }: { meta: Meta }) {
  const [src, setSrc] = useState<any[]>([])
  useEffect(() => {
    api.sources().then(setSrc).catch(() => setSrc([]))
  }, [])
  return (
    <div className="page grid2">
      <div className="card">
        <h3>Сцены Sentinel-2 L2A (конец сезона абляции)</h3>
        <div className="tablewrap">
          <table>
            <thead><tr><th>Год</th><th>Дата</th><th>Сцены</th><th>Облака / нет данных</th></tr></thead>
            <tbody>{meta.s2.map((s) => <tr key={s.year}><td>{s.year}</td><td>{s.datetime.slice(0, 10)}</td><td className="mono small" style={{ wordBreak: 'break-all' }}>{s.items}</td><td>{fmt(100 * s.cloud_left, 1)}%</td></tr>)}</tbody>
          </table>
        </div>
        <h3 style={{ marginTop: 18 }}>Сцены Landsat Collection 2 L2</h3>
        <div className="tablewrap" style={{ maxHeight: 320 }}>
          <table>
            <thead><tr><th>Год</th><th>Дата</th><th>Спутник</th><th>Надёжно</th></tr></thead>
            <tbody>{meta.landsat.map((s) => <tr key={s.year}><td>{s.year}</td><td>{s.date}</td><td>{s.platform}</td><td>{s.reliable ? 'да' : 'нет'}</td></tr>)}</tbody>
          </table>
        </div>
      </div>
      <div className="card">
        <h3>Источники</h3>
        <ul className="src">
          {src.map((s, i) => <li key={i}><b>{s.name}</b> — {s.use}. <span className="muted">{s.license}</span> {s.url && <a href={s.url} target="_blank">ссылка</a>}</li>)}
        </ul>
        <h3>Ограничения (важно)</h3>
        <ul className="src">
          <li>Площадь водосбора по KML: {fmt(meta.watershed_area_km2, 1)} км². Гидрологическая корректность полигона (MERIT) не проверялась.</li>
          <li>Метки для обучения — слабые: каталог RGI 7 (контуры 2002 г.) + спектральные правила; независимой экспертной разметки нет.</li>
          <li>Остаточный сезонный снег на дату снимка завышает площадь льда; облака помечаются «нет данных», а не «нет льда».</li>
          <li>Изменение площади не равно изменению массы или объёма ледника; линейный тренд — иллюстрация, а не климатическая модель.</li>
          <li>Озёра выделены автоматически (NDWI); статус не является оценкой опасности прорыва. Платформа не является системой оповещения.</li>
          <li>Copernicus DEM отражает поверхность 2011–2015 гг.; 3D-рельеф — для наглядности.</li>
        </ul>
      </div>
    </div>
  )
}
