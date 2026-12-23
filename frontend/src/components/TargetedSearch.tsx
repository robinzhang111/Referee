import { useState, type ReactNode } from 'react'
import { sensitivityLabels, type SearchWindow, type WhistleSensitivity } from '../types/api'
import { Alert } from './ui'

export function parseMemoryPoints(text: string, radius: number, duration: number): SearchWindow[] {
  const windows = text.split(/\r?\n/).flatMap((raw, index) => {
    const line = raw.trim()
    if (!line) return []
    const [time, ...notes] = line.split(/\s+/)
    const parts = time.split(':')
    const valid = parts.length <= 3 && parts.every((part, i) =>
      (i === parts.length - 1 ? /^\d+(?:\.\d+)?$/ : /^\d+$/).test(part) &&
      (i === 0 || Number(part) < 60))
    const center = parts.reduce((seconds, part) => seconds * 60 + Number(part), 0)
    if (!valid || !Number.isFinite(center)) throw new Error(`第 ${index + 1} 行时间无效，请用 MM:SS、HH:MM:SS 或秒数。`)
    if (center > duration) throw new Error(`第 ${index + 1} 行超出素材时长。`)
    return [{ center_sec: center, radius_sec: radius, label: notes.join(' ') }]
  })
  if (!windows.length || windows.length > 20) throw new Error('请输入 1–20 个记忆时间点。')
  return windows
}

export default function TargetedSearch({ defaultRadius, duration, text, setText, onSearch, busy, sensitivity = 'balanced', onSensitivityChange, children }: {
  defaultRadius: number
  duration: number
  text: string
  setText: (text: string) => void
  onSearch: (windows: SearchWindow[]) => void
  busy: boolean
  sensitivity?: WhistleSensitivity
  onSensitivityChange?: (value: WhistleSensitivity) => void
  children: ReactNode
}) {
  const [radius, setRadius] = useState<number>()
  const [error, setError] = useState('')
  return <section className="panel mb-5" aria-labelledby="targeted-heading">
    <h2 id="targeted-heading">按记忆时间定向找片</h2>
    <form className="mt-3" onSubmit={event => {
      event.preventDefault()
      if (busy || !duration) return
      try {
        const windows = parseMemoryPoints(text, radius ?? defaultRadius, duration)
        setError('')
        onSearch(windows)
      } catch (error) { setError((error as Error).message) }
    }}>
      <label>记忆时间与备注<textarea rows={3} value={text} onChange={event => setText(event.target.value)} placeholder={'18:00 掩护犯规\n35:30 走步\n1:08:10 违体'} /></label>
      <div className="flex flex-wrap items-end gap-2">
        <label>搜索半径<select value={radius ?? defaultRadius} onChange={event => setRadius(Number(event.target.value))}>
          {[...new Set([30, 60, 90, 180, defaultRadius])].sort((a, b) => a - b).map(value => <option key={value} value={value}>±{value} 秒</option>)}
        </select></label>
        <label>哨声灵敏度<select aria-label="哨声灵敏度" value={sensitivity} onChange={event => onSensitivityChange?.(event.target.value as WhistleSensitivity)}>
          {(Object.entries(sensitivityLabels) as [WhistleSensitivity, string][]).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <button className="primary" disabled={busy || !duration || !text.trim()}>秒级搜附近哨声</button>
      </div>
      <Alert message={error} />
    </form>
    {children}
  </section>
}
