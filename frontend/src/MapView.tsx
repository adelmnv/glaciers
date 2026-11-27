import { useEffect, useRef, useState } from 'react'
import maplibregl, { Map as MLMap, StyleSpecification } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'

export type Side = {
  imagery: string // имя растрового слоя, напр. s2rgb_2024, lsrgb_1990, или '' (без снимка)
  year: number // год для слоёв модели
}

export type MapOptions = {
  left: Side
  right: Side
  swipe: boolean
  terrain3d: boolean
  showProb: boolean
  showModel: boolean
  showRgi: boolean
  showWatershed: boolean
  showLakes: boolean
  showHillshade: boolean
  colorByChange: boolean
  glaciers: GeoJSON.FeatureCollection | null
  bounds: [number, number, number, number]
  hasProb: (year: number) => boolean
  selected: string | null
  onGlacierClick: (id: string) => void
  onLakeClick: (id: string) => void
}

const OSM = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'

function baseStyle(): StyleSpecification {
  return {
    version: 8,
    sources: {
      osm: { type: 'raster', tiles: [OSM], tileSize: 256, maxzoom: 18, attribution: '© OpenStreetMap' },
      terrain: { type: 'raster-dem', tiles: [location.origin + '/api/terrain/{z}/{x}/{y}.png?v=2'], tileSize: 256, encoding: 'terrarium', maxzoom: 13 },
    },
    layers: [{ id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -0.4 } }],
  }
}

function tileUrl(layer: string) {
  return location.origin + `/api/tiles/${layer}/{z}/{x}/{y}.png`
}

function setRaster(map: MLMap, id: string, layer: string | null, before?: string, opacity = 1) {
  const srcId = id + '-src'
  const cur = (map.getSource(srcId) as any)?._layerName
  if (cur === layer) return
  if (map.getLayer(id)) map.removeLayer(id)
  if (map.getSource(srcId)) map.removeSource(srcId)
  if (!layer) return
  map.addSource(srcId, { type: 'raster', tiles: [tileUrl(layer)], tileSize: 256, maxzoom: 15, attribution: layer.startsWith('ls') ? 'Landsat: USGS / Planetary Computer' : 'Sentinel-2: ESA Copernicus / Earth Search' })
  ;(map.getSource(srcId) as any)._layerName = layer
  map.addLayer({ id, type: 'raster', source: srcId, paint: { 'raster-opacity': opacity, 'raster-fade-duration': 0 } }, before && map.getLayer(before) ? before : undefined)
}

function setGeojson(map: MLMap, id: string, url: string | GeoJSON.FeatureCollection | null) {
  const src = map.getSource(id) as maplibregl.GeoJSONSource | undefined
  if (!url) return
  if (src) {
    if ((src as any)._gwUrl !== url) {
      src.setData(url as any)
      ;(src as any)._gwUrl = url
    }
  } else {
    map.addSource(id, { type: 'geojson', data: url as any })
    ;(map.getSource(id) as any)._gwUrl = url
  }
}

const changeColor: any = [
  'case',
  ['==', ['get', 'dA_pct'], null], '#9aa4ad',
  ['interpolate', ['linear'], ['get', 'dA_pct'], -40, '#b2182b', -20, '#ef8a62', -5, '#fddbc7', 0, '#f7f7f7', 5, '#d1e5f0', 20, '#67a9cf'],
]

function vis(b: boolean) {
  return b ? 'visible' : 'none'
}

function ensureVectorLayers(map: MLMap, o: MapOptions, side: Side, interactive: boolean) {
  setGeojson(map, 'ws', '/api/vectors/watershed.geojson')
  if (o.glaciers) setGeojson(map, 'rgi', o.glaciers)
  setGeojson(map, 'model', `/api/vectors/glaciers_${side.year}.geojson`)
  setGeojson(map, 'lakes', '/api/vectors/lakes.geojson')
  if (!map.getLayer('ws-line')) {
    map.addLayer({ id: 'ws-line', type: 'line', source: 'ws', paint: { 'line-color': '#ff3b30', 'line-width': 2.5, 'line-dasharray': [3, 2] } })
  }
  if (map.getSource('rgi') && !map.getLayer('rgi-fill')) {
    map.addLayer({ id: 'rgi-fill', type: 'fill', source: 'rgi', paint: { 'fill-color': changeColor, 'fill-opacity': 0.55 } })
    map.addLayer({ id: 'rgi-line', type: 'line', source: 'rgi', paint: { 'line-color': '#ffd60a', 'line-width': 1.2 } })
    map.addLayer({ id: 'rgi-sel', type: 'line', source: 'rgi', paint: { 'line-color': '#ff00ff', 'line-width': 3 }, filter: ['==', ['get', 'rgi_id'], ''] })
    if (interactive) {
      map.on('click', 'rgi-fill', (e) => {
        const f = e.features?.[0]
        if (f) (map as any)._gwOpts.onGlacierClick(String(f.properties!.rgi_id))
      })
      map.on('mouseenter', 'rgi-fill', () => (map.getCanvas().style.cursor = 'pointer'))
      map.on('mouseleave', 'rgi-fill', () => (map.getCanvas().style.cursor = ''))
    }
  }
  if (!map.getLayer('model-line')) {
    map.addLayer({ id: 'model-fill', type: 'fill', source: 'model', paint: { 'fill-color': '#00e5ff', 'fill-opacity': 0.18 } })
    map.addLayer({ id: 'model-line', type: 'line', source: 'model', paint: { 'line-color': '#00e5ff', 'line-width': 1.4 } })
  }
  if (!map.getLayer('lakes-fill')) {
    map.addLayer({ id: 'lakes-fill', type: 'fill', source: 'lakes', paint: { 'fill-color': ['case', ['==', ['get', 'reliable'], true], '#0a84ff', '#7fb3ff'], 'fill-opacity': 0.8 } })
    map.addLayer({ id: 'lakes-line', type: 'line', source: 'lakes', paint: { 'line-color': '#003a8c', 'line-width': 1.2 } })
    if (interactive) {
      map.on('click', 'lakes-fill', (e) => {
        const f = e.features?.[0]
        if (f) (map as any)._gwOpts.onLakeClick(String(f.properties!.lake_id))
      })
    }
  }
  map.setLayoutProperty('ws-line', 'visibility', vis(o.showWatershed))
  if (map.getLayer('rgi-fill')) {
    map.setLayoutProperty('rgi-fill', 'visibility', vis(o.showRgi))
    map.setLayoutProperty('rgi-line', 'visibility', vis(o.showRgi))
    map.setPaintProperty('rgi-fill', 'fill-color', o.colorByChange ? changeColor : '#ffd60a')
    map.setPaintProperty('rgi-fill', 'fill-opacity', o.colorByChange ? 0.55 : 0.08)
    map.setFilter('rgi-sel', ['==', ['get', 'rgi_id'], o.selected ?? ''])
  }
  map.setLayoutProperty('model-fill', 'visibility', vis(o.showModel))
  map.setLayoutProperty('model-line', 'visibility', vis(o.showModel))
  map.setLayoutProperty('lakes-fill', 'visibility', vis(o.showLakes))
  map.setLayoutProperty('lakes-line', 'visibility', vis(o.showLakes))
}

function apply(map: MLMap, o: MapOptions, side: Side, interactive: boolean) {
  if (!map.isStyleLoaded()) return
  // актуальные колбэки для обработчиков кликов (иначе замыкание первого рендера)
  ;(map as any)._gwOpts = o
  setRaster(map, 'hillshade', o.showHillshade ? 'hillshade' : null, undefined, 0.5)
  setRaster(map, 'imagery', side.imagery || null)
  setRaster(map, 'prob', o.showProb && o.hasProb(side.year) ? `prob_${side.year}` : null)
  ensureVectorLayers(map, o, side, interactive)
  // порядок: подложка -> отмывка -> снимок -> вероятность -> векторы
  for (const id of ['hillshade', 'imagery', 'prob']) if (map.getLayer(id)) map.moveLayer(id, 'ws-line')
  for (const id of ['rgi-fill', 'model-fill', 'lakes-fill', 'rgi-line', 'model-line', 'lakes-line', 'rgi-sel', 'ws-line'])
    if (map.getLayer(id)) map.moveLayer(id)
  if (o.terrain3d) {
    map.setTerrain({ source: 'terrain', exaggeration: 1.4 })
    if (map.getPitch() < 30) map.easeTo({ pitch: 60, duration: 800 })
  } else {
    map.setTerrain(null)
    if (map.getPitch() > 0) map.easeTo({ pitch: 0, duration: 500 })
  }
}

export default function MapView(o: MapOptions) {
  const aRef = useRef<HTMLDivElement>(null)
  const bRef = useRef<HTMLDivElement>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const maps = useRef<{ a?: MLMap; b?: MLMap }>({})
  const [pos, setPos] = useState(0.5)
  const [ready, setReady] = useState(0)

  useEffect(() => {
    const [w, s, e, n] = o.bounds
    const common = { style: baseStyle(), bounds: [w, s, e, n] as [number, number, number, number], fitBoundsOptions: { padding: 30 }, maxPitch: 75, attributionControl: { compact: true } as any }
    const a = new maplibregl.Map({ container: aRef.current!, ...common })
    const b = new maplibregl.Map({ container: bRef.current!, ...common, interactive: true })
    a.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right')
    a.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left')
    maps.current = { a, b }
    ;(window as any).__gw = { a, b } // для отладки из консоли браузера
    let syncing = false
    const sync = (from: MLMap, to: MLMap) => () => {
      if (syncing) return
      syncing = true
      to.jumpTo({ center: from.getCenter(), zoom: from.getZoom(), bearing: from.getBearing(), pitch: from.getPitch() })
      syncing = false
    }
    a.on('move', sync(a, b))
    b.on('move', sync(b, a))
    let n0 = 0
    const onLoad = () => {
      n0++
      if (n0 === 2) setReady((r) => r + 1)
    }
    a.on('load', onLoad)
    b.on('load', onLoad)
    return () => {
      a.remove()
      b.remove()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const { a, b } = maps.current
    if (!a || !b || !ready) return
    apply(a, o, o.left, true)
    apply(b, { ...o, terrain3d: o.terrain3d }, o.right, true)
  })

  useEffect(() => {
    const { a, b } = maps.current
    if (!a || !b) return
    setTimeout(() => {
      a.resize()
      b.resize()
    }, 50)
  }, [o.swipe])

  // зум на выбранный ледник
  useEffect(() => {
    const { a } = maps.current
    if (!a || !o.selected || !o.glaciers) return
    const f = o.glaciers.features.find((f) => (f.properties as any).rgi_id === o.selected)
    if (!f) return
    const coords: number[][] = []
    const walk = (c: any) => (typeof c[0] === 'number' ? coords.push(c) : c.forEach(walk))
    walk((f.geometry as any).coordinates)
    const xs = coords.map((c) => c[0]),
      ys = coords.map((c) => c[1])
    a.fitBounds([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], { padding: 120, maxZoom: 14, duration: 800 })
  }, [o.selected])

  const onDrag = (e: React.PointerEvent) => {
    const r = wrap.current!.getBoundingClientRect()
    const move = (ev: PointerEvent) => setPos(Math.min(0.98, Math.max(0.02, (ev.clientX - r.left) / r.width)))
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    e.preventDefault()
  }

  return (
    <div className="map-wrap" ref={wrap}>
      <div ref={aRef} className="map" />
      <div ref={bRef} className="map map-b" style={{ clipPath: o.swipe ? `inset(0 0 0 ${pos * 100}%)` : 'inset(0 0 0 100%)', pointerEvents: o.swipe ? 'auto' : 'none' }} />
      {o.swipe && (
        <>
          <div className="swipe-bar" style={{ left: `${pos * 100}%` }} onPointerDown={onDrag}>
            <div className="swipe-handle">⟷</div>
          </div>
          <div className="swipe-label left">{label(o.left)}</div>
          <div className="swipe-label right">{label(o.right)}</div>
        </>
      )}
    </div>
  )
}

function label(s: Side) {
  if (!s.imagery) return `модель ${s.year}`
  const [kind, y] = s.imagery.split('_')
  const k = kind === 's2rgb' ? 'Sentinel-2' : kind === 's2swir' ? 'Sentinel-2 (SWIR)' : 'Landsat'
  return `${k} · ${y}`
}
