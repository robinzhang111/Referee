const WIDE_MIN_WIDTH = 2300
const WIDE_MAX_WIDTH = 3000
const WIDE_BASE_WIDTH = 2048
const MIN_SCALE = 1.15
const MAX_SCALE = 1.35
const LOW_DPI_MAX = 1.05

let currentScale = 1
let resizeBound = false

export function uiScale() {
  return currentScale
}

export function computeUiScale() {
  if (typeof window === 'undefined') return 1
  const width = window.innerWidth || 0
  const dpr = window.devicePixelRatio || 1
  if (width < WIDE_MIN_WIDTH || width > WIDE_MAX_WIDTH || dpr > LOW_DPI_MAX) return 1
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.round((width / WIDE_BASE_WIDTH) * 100) / 100))
}

export function applyUiScale() {
  if (typeof document === 'undefined') return 1
  const scale = computeUiScale()
  currentScale = scale
  const root = document.documentElement
  root.style.setProperty('--ui-scale', String(scale))
  root.dataset.uiScale = String(scale)
  return scale
}

export function initUiScale() {
  applyUiScale()
  if (resizeBound || typeof window === 'undefined') return
  resizeBound = true
  window.addEventListener('resize', applyUiScale)
  window.addEventListener('orientationchange', applyUiScale)
}
