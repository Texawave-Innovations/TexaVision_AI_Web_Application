// 3D tilt + spotlight for cards: one delegated listener, no per-component code. Skipped for touch and reduced-motion.
const OK = '.card, .kpi'
export function installFx() {
  if (typeof window === 'undefined' || window.__fx) return
  window.__fx = true
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches
  if (reduce || !fine) return
  document.addEventListener('pointermove', (e) => {
    const el = e.target.closest?.(OK)
    if (!el || el.closest('.modal')) return
    const r = el.getBoundingClientRect()
    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height
    const k = r.width > 520 ? 1.2 : 5   // big cards tilt less than small KPI tiles
    el.classList.add('tilt')
    el.style.setProperty('--ry', `${((x - 0.5) * k).toFixed(2)}deg`)
    el.style.setProperty('--rx', `${((0.5 - y) * k).toFixed(2)}deg`)
    el.style.setProperty('--mx', `${(x * 100).toFixed(1)}%`)
    el.style.setProperty('--my', `${(y * 100).toFixed(1)}%`)
  }, { passive: true })
  document.addEventListener('pointerout', (e) => {
    const el = e.target.closest?.(OK)
    if (el && !el.contains(e.relatedTarget)) { el.style.setProperty('--rx', '0deg'); el.style.setProperty('--ry', '0deg') }
  }, { passive: true })
}
