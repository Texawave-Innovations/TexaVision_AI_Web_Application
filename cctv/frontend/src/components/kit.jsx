// TexaVision design system: icons, page header, KPI cards, charts (hand-written SVG, no dependency), states, controls.
// Data rules: `null`/`undefined` means "unavailable" and is never drawn or shown as 0.
import { useEffect, useRef, useState } from 'react'

const P = {
  dashboard: 'M3 13h8V3H3zM13 21h8v-6h-8zM13 3v8h8V3zM3 21h8v-6H3z',
  camera: 'M3 7h4l2-3h6l2 3h4v13H3zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
  seat: 'M6 3h9a2 2 0 0 1 2 2v7H6zM4 12h15v4H4zM7 16v5M16 16v5',
  chart: 'M3 3v18h18M7 15l4-4 3 3 5-6',
  bell: 'M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10 21a2 2 0 0 0 4 0',
  alert: 'M12 3l10 18H2zM12 10v5M12 18h.01',
  rule: 'M4 6h16M4 12h10M4 18h6M17 15l2 2 3-4',
  building: 'M4 21V4h10v17M14 9h6v12M8 8h2M8 12h2M8 16h2M17 13h1M17 17h1M3 21h18',
  users: 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 4a4 4 0 0 1 0 7M19 15c2 .8 3 2.5 3 6',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 3.5-6 8-6s8 2 8 6',
  audit: 'M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5',
  refresh: 'M20 11a8 8 0 0 0-14-4M4 4v4h4M4 13a8 8 0 0 0 14 4M20 20v-4h-4',
  plus: 'M12 5v14M5 12h14',
  check: 'M4 12l5 5L20 6',
  x: 'M6 6l12 12M18 6L6 18',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v6M12 7.5h.01',
  download: 'M12 3v12M7 11l5 5 5-5M4 21h16',
  filter: 'M3 5h18l-7 8v6l-4 2v-8z',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  trend: 'M3 17l6-6 4 4 8-9M15 6h6v6',
  chevron: 'M9 6l6 6-6 6',
  play: 'M7 4l13 8-13 8z',
  mail: 'M3 5h18v14H3zM3 7l9 7 9-7',
  card: 'M2 6h20v12H2zM2 10h20M6 15h4',
  link: 'M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1',
  pause: 'M7 4h4v16H7zM13 4h4v16h-4z',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4',
  key: 'M14 10a5 5 0 1 0-4 4.9L12 17h2v2h2v2h3v-3l-5-5.1A5 5 0 0 0 14 10z',
  sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  moon: 'M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
}
export const Icon = ({ name, size = 18, className = '', title }) => (
  <svg className={`ico ${className}`} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" role={title ? 'img' : undefined} aria-label={title} aria-hidden={title ? undefined : true}><path d={P[name] || P.info} /></svg>)

// ---- page header: breadcrumb + the page's single <h1> + actions -----------------------------------------------------
export function PageHeader({ icon, title, subtitle, crumbs = [], actions }) {
  return (
    <header className="pghead">
      <div className="pghead-main">
        <nav className="crumbs" aria-label="Breadcrumb">
          <a href="#/dashboard">Home</a>{crumbs.map((c) => <span key={c}><Icon name="chevron" size={12} />{c}</span>)}
        </nav>
        <h1 className="page-title">{icon && <span className="pghead-ico"><Icon name={icon} size={20} /></span>}{title}</h1>
        {subtitle && <p className="pghead-sub">{subtitle}</p>}
      </div>
      {actions && <div className="pghead-actions">{actions}</div>}
    </header>)
}

// ---- cards -------------------------------------------------------------------------------------------------------
export function Card({ title, subtitle, icon, actions, children, className = '', pad = true, label }) {
  return (
    <section className={`card ${className}`} aria-label={label || title}>
      {(title || actions) && (
        <header className="card-head">
          <div className="card-title">{icon && <Icon name={icon} size={16} />}<div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div></div>
          {actions && <div className="card-actions">{actions}</div>}
        </header>)}
      <div className={pad ? 'card-body' : ''}>{children}</div>
    </section>)
}

// value === null/undefined -> "N/A" + "unavailable" (distinct from a real 0)
// Animated count-up for numeric KPI values. First mount counts up from 0; later changes animate from the value currently shown (no restart
// from 0 on polling). The last frame is always the exact source value (never a rounded one). Non-numbers, null and reduced-motion render as-is.
const reduced = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
const isNum = (x) => typeof x === 'number' && Number.isFinite(x)
const decimals = (x) => Math.min(2, (String(x).split('.')[1] || '').length)
function CountUp({ value }) {
  const [v, setV] = useState(() => (isNum(value) && !reduced() ? 0 : value))
  const shown = useRef(isNum(v) ? v : 0)
  useEffect(() => {
    if (!isNum(value) || reduced()) { shown.current = isNum(value) ? value : 0; setV(value); return undefined }
    const from = shown.current, dec = Math.max(decimals(value), decimals(from))
    if (from === value) { setV(value); return undefined }
    let raf, t0
    const step = (t) => {
      t0 = t0 ?? t
      const k = Math.min(1, (t - t0) / 700), e = 1 - Math.pow(1 - k, 3)
      const cur = k >= 1 ? value : Number((from + (value - from) * e).toFixed(dec))   // exact value on the final frame
      shown.current = cur; setV(cur)
      if (k < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [value])
  return <>{v}</>
}

export function KpiCard({ icon, label, value, unit, hint, tone = '', loading, spark, onClick, unavailable = 'Unavailable' }) {
  const na = value == null
  const body = (
    <>
      <div className="kpi-top"><span className={`kpi-ico tone-${tone || 'blue'}`}><Icon name={icon || 'chart'} size={18} /></span><span className="kpi-label">{label}</span></div>
      {loading ? <div className="skel skel-kpi" /> : (
        <div className={`kpi-value ${na ? 'na' : ''} ${tone ? `tone-text-${tone}` : ''}`}>{na ? 'N/A' : <CountUp value={value} />}{!na && unit && <small>{unit}</small>}</div>)}
      <div className="kpi-foot">{na && !loading ? <span className="kpi-na">{unavailable}</span> : <span>{hint}</span>}{spark && <Sparkline values={spark} />}</div>
    </>)
  return onClick ? <button className="kpi kpi-click" onClick={onClick}>{body}</button> : <div className="kpi">{body}</div>
}
export const KpiGrid = ({ children }) => <div className="kpi-grid">{children}</div>

// ---- states ----------------------------------------------------------------------------------------------------
export const EmptyState = ({ icon = 'info', title, children, action }) => (
  <div className="state state-empty"><span className="state-ico"><Icon name={icon} size={22} /></span><strong>{title}</strong>{children && <p>{children}</p>}{action}</div>)
export const ErrorState = ({ error, onRetry, title = 'Could not load this section' }) => error ? (
  <div className="state state-error" role="alert"><span className="state-ico"><Icon name="alert" size={22} /></span><strong>{title}</strong><p>{error}</p>
    {onRetry && <button onClick={onRetry}><Icon name="refresh" size={14} /> Try again</button>}</div>) : null
export const Skeleton = ({ h = 16, w = '100%', r = 8 }) => <div className="skel" style={{ height: h, width: w, borderRadius: r }} aria-hidden="true" />
export const SkeletonBlock = ({ rows = 3, label = 'Loading' }) => (
  <div className="skel-block" role="status" aria-label={label}>{Array.from({ length: rows }, (_, i) => <Skeleton key={i} h={14} w={`${92 - i * 14}%`} />)}</div>)

// ---- controls ------------------------------------------------------------------------------------------------------
// `tabs` renders an ARIA tablist (section switchers); otherwise a pressed-state button group (filters, ranges).
export function Segmented({ value, options, onChange, label, tabs = false }) {
  return (
    <div className="seg" role={tabs ? 'tablist' : 'group'} aria-label={label}>
      {options.map(([v, l]) => tabs
        ? <button key={v} type="button" role="tab" className={value === v ? 'on' : ''} aria-selected={value === v} onClick={() => onChange(v)}>{l}</button>
        : <button key={v} type="button" className={value === v ? 'on' : ''} aria-pressed={value === v} onClick={() => onChange(v)}>{l}</button>)}
    </div>)
}
export const SearchBox = ({ value, onChange, placeholder = 'Search', label = 'Search' }) => (
  <label className="searchbox"><Icon name="search" size={15} /><input type="search" aria-label={label} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} /></label>)
export const StatusDot = ({ tone = 'muted', label }) => <span className={`sdot sdot-${tone}`}><i aria-hidden="true" />{label}</span>
export function Progress({ value, max, tone, label }) {
  const na = value == null || !max
  const p = na ? 0 : Math.min(100, (value / max) * 100)
  const t = tone || (p >= 90 ? 'red' : p >= 70 ? 'amber' : 'blue')
  return (
    <div className="prog" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max || 0} aria-valuenow={na ? undefined : value}>
      <div className={`prog-fill tone-bg-${t}`} style={{ width: `${p}%` }} />
    </div>)
}

// ---- charts ------------------------------------------------------------------------------------------------------
export function Sparkline({ values, tone = 'blue', w = 84, h = 28 }) {
  const v = values.filter((x) => x != null)
  if (v.length < 2) return null
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1
  const pts = values.map((x, i) => (x == null ? null : [(i / (values.length - 1)) * w, h - 3 - ((x - lo) / span) * (h - 6)]))
  let d = '', pen = false
  pts.forEach((p) => { if (!p) { pen = false; return } d += `${pen ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`; pen = true })
  return <svg className={`spark spark-${tone}`} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true"><path d={d} fill="none" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
}

// Interactive trend: data = [{ label, value (number|null), detail?: string[] }]. mode 'area' (line+fill) or 'bar'.
export function TrendChart({ data, unit = '%', max = 100, mode = 'area', height = 240, name = 'value', tone = 'blue', fmt = (v) => `${Number(v).toFixed(1)}${unit}` }) {
  const wrap = useRef(null)
  const [hi, setHi] = useState(null)
  const W = 760, H = height, L = 44, R = 12, T = 14, B = 34
  const iw = W - L - R, ih = H - T - B, n = data.length
  const real = data.filter((d) => d.value != null)
  const top = max ?? Math.max(1, ...real.map((d) => d.value)) * 1.1
  const y = (v) => T + ih - (Math.min(v, top) / top) * ih
  const x = (i) => (n === 1 ? L + iw / 2 : L + (i / (n - 1)) * iw)
  const slot = iw / Math.max(n, 1), bw = Math.max(2, Math.min(40, slot * 0.66))
  const bx = (i) => L + slot * i + slot / 2
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * top)
  const every = Math.max(1, Math.ceil(n / 8))
  let line = '', area = ''
  if (mode === 'area') {
    let seg = []
    const flush = () => { if (seg.length) { line += `M${seg.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}`; area += `M${seg[0][0].toFixed(1)} ${T + ih}L${seg.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}L${seg[seg.length - 1][0].toFixed(1)} ${T + ih}Z`; seg = [] } }
    data.forEach((d, i) => { if (d.value == null) flush(); else seg.push([x(i), y(d.value)]) })
    flush()
  }
  const onMove = (e) => {
    const r = wrap.current.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * W
    const i = mode === 'bar' ? Math.floor((px - L) / slot) : Math.round(((px - L) / iw) * (n - 1))
    setHi(i >= 0 && i < n ? i : null)
  }
  const cur = hi != null ? data[hi] : null
  const cx = hi != null ? (mode === 'bar' ? bx(hi) : x(hi)) : 0
  return (
    <div className="chart" ref={wrap} onMouseMove={onMove} onMouseLeave={() => setHi(null)} onTouchStart={(e) => onMove(e.touches[0])} onTouchMove={(e) => onMove(e.touches[0])}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${name} chart, ${real.length} of ${n} periods have data`}>
        <defs>
          <linearGradient id={`g-${tone}`} x1="0" x2="0" y1="0" y2="1"><stop offset="0" className={`stop-${tone}`} stopOpacity=".35" /><stop offset="1" className={`stop-${tone}`} stopOpacity="0" /></linearGradient>
          <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#8b94a3" strokeWidth="1.5" opacity=".35" /></pattern>
        </defs>
        {ticks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="c-grid" /><text x={L - 8} y={y(t) + 4} textAnchor="end" className="c-axis">{Math.round(t * 10) / 10}{unit === '%' ? '%' : ''}</text></g>)}
        {data.map((d, i) => d.value == null && (mode === 'bar'
          ? <rect key={`na${i}`} x={bx(i) - bw / 2} y={T} width={bw} height={ih} fill="url(#hatch)" />
          : <rect key={`na${i}`} x={x(i) - Math.max(4, slot / 2)} y={T} width={Math.max(8, slot)} height={ih} fill="url(#hatch)" opacity=".6" />))}
        {mode === 'area' && <><path d={area} fill={`url(#g-${tone})`} /><path d={line} className={`c-line c-${tone}`} fill="none" strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" /></>}
        {mode === 'area' && data.map((d, i) => d.value != null && <circle key={i} cx={x(i)} cy={y(d.value)} r={hi === i ? 5 : n > 40 ? 0 : 2.6} className={`c-dot c-${tone}`} />)}
        {mode === 'bar' && data.map((d, i) => d.value != null && <rect key={i} x={bx(i) - bw / 2} y={y(d.value)} width={bw} height={Math.max(1, T + ih - y(d.value))} rx="3" className={`c-bar c-${tone}`} opacity={hi == null || hi === i ? 1 : 0.45} />)}
        {data.map((d, i) => i % every === 0 && <text key={i} x={mode === 'bar' ? bx(i) : x(i)} y={H - 12} textAnchor="middle" className="c-axis">{d.label}</text>)}
        {hi != null && mode === 'area' && <line x1={cx} x2={cx} y1={T} y2={T + ih} className="c-cursor" />}
        {real.length === 0 && <text x={W / 2} y={H / 2} textAnchor="middle" className="c-axis">No data recorded for this range</text>}
      </svg>
      {cur && (
        <div className="c-tip" style={{ left: `${(cx / W) * 100}%`, transform: cx / W > 0.7 ? 'translate(-100%, 0)' : 'translate(8px, 0)' }} role="status">
          <b>{cur.label}</b>
          <span>{cur.value == null ? 'No data recorded' : `${name}: ${fmt(cur.value)}`}</span>
          {(cur.detail || []).map((l) => <small key={l}>{l}</small>)}
        </div>)}
    </div>)
}

// Donut / ring. segments = [{label, value, tone}]; empty total -> "No data" (never an empty ring that looks like 0%).
export function Donut({ segments, center, sub, size = 150 }) {
  const total = segments.reduce((a, s) => a + (s.value || 0), 0)
  const r = 52, c = 2 * Math.PI * r
  let off = 0
  return (
    <div className="donut">
      <svg width={size} height={size} viewBox="0 0 140 140" role="img" aria-label={total ? segments.map((s) => `${s.label} ${s.value}`).join(', ') : 'No data'}>
        <circle cx="70" cy="70" r={r} fill="none" strokeWidth="16" className="donut-track" />
        {total > 0 && segments.filter((s) => s.value > 0).map((s) => {
          const len = (s.value / total) * c, el = <circle key={s.label} cx="70" cy="70" r={r} fill="none" strokeWidth="16" className={`donut-seg tone-stroke-${s.tone}`} strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-off} transform="rotate(-90 70 70)"><title>{`${s.label}: ${s.value}`}</title></circle>
          off += len; return el
        })}
        <text x="70" y="68" textAnchor="middle" className="donut-c">{total ? center : 'N/A'}</text>
        <text x="70" y="86" textAnchor="middle" className="donut-s">{total ? sub : 'no data'}</text>
      </svg>
      <ul className="legend">{segments.map((s) => <li key={s.label}><i className={`tone-bg-${s.tone}`} />{s.label}<b>{s.value ?? '—'}</b></li>)}</ul>
    </div>)
}

// Ranked horizontal bars. rows = [{ label, value (null=no data), sub }], max default 100 (percent).
export function BarList({ rows, max = 100, unit = '%', tone = 'blue', empty = 'No data' }) {
  if (!rows.length) return <EmptyState icon="chart" title={empty} />
  return (
    <ul className="barlist">
      {rows.map((r) => (
        <li key={r.label}>
          <div className="bl-top"><span className="bl-label" title={r.label}>{r.label}</span><b>{r.value == null ? <em>no data</em> : `${Math.round(r.value * 10) / 10}${unit}`}</b></div>
          <div className="bl-track">{r.value != null && <div className={`bl-fill tone-bg-${r.tone || tone}`} style={{ width: `${Math.min(100, (r.value / max) * 100)}%` }} />}</div>
          {r.sub && <small>{r.sub}</small>}
        </li>))}
    </ul>)
}

// Stacked share bar (occupied / empty / unknown seconds etc.). parts = [{label, value, tone}]
export function StackBar({ parts }) {
  const total = parts.reduce((a, p) => a + (p.value || 0), 0)
  if (!total) return <EmptyState icon="chart" title="No time recorded in this range" />
  return (
    <div>
      <div className="stack" role="img" aria-label={parts.map((p) => `${p.label} ${Math.round((p.value / total) * 100)}%`).join(', ')}>
        {parts.filter((p) => p.value > 0).map((p) => <span key={p.label} className={`tone-bg-${p.tone}`} style={{ width: `${(p.value / total) * 100}%` }} title={`${p.label}: ${p.fmt ? p.fmt(p.value) : p.value}`} />)}
      </div>
      <ul className="legend legend-row">{parts.map((p) => <li key={p.label}><i className={`tone-bg-${p.tone}`} />{p.label}<b>{p.fmt ? p.fmt(p.value) : p.value}</b></li>)}</ul>
    </div>)
}
