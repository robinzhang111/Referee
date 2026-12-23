import { useEffect, useRef, useState } from 'react'
import type { Waveform, WhistleEventOut } from '../types/api'
import { timeLabel } from './ui'

export function clampRange(start: number, end: number, duration: number): [number, number] {
  const limit = Math.max(0.1, duration)
  const safeStart = Math.min(Math.max(0, Number.isFinite(start) ? start : 0), limit - 0.1)
  return [safeStart, Math.min(limit, Math.max(safeStart + 0.1, Number.isFinite(end) ? end : limit))]
}
interface Props {
  waveform: Waveform | null; duration: number; events: WhistleEventOut[]; currentTime: number
  selectedId?: string; start: number; end: number
  onSeek: (time: number) => void; onSelect: (event: WhistleEventOut) => void; onRangeChange: (start: number, end: number) => void
}
export default function WaveformTimeline({ waveform, duration, events, currentTime, selectedId, start, end, onSeek, onSelect, onRangeChange }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null), track = useRef<HTMLDivElement>(null), drag = useRef<'start' | 'end' | null>(null)
  const [windowSize, setWindowSize] = useState(0), [offset, setOffset] = useState(0)
  const span = Math.max(0.1, windowSize ? Math.min(windowSize, duration) : duration), left = Math.min(offset, Math.max(0, duration - span))
  const percent = (time: number) => (time - left) / span * 100
  useEffect(() => {
    function draw() {
      const element = canvas.current
      if (!element) return
      const width = element.clientWidth, height = 148, scale = window.devicePixelRatio || 1
      element.width = width * scale; element.height = height * scale
      const context = element.getContext('2d'); if (!context) return
      context.scale(scale, scale); context.clearRect(0, 0, width, height)
      context.strokeStyle = '#25394c'; context.lineWidth = 1
      for (let i = 0; i < 7; i++) { const x = width * i / 6; context.beginPath(); context.moveTo(x, 0); context.lineTo(x, height); context.stroke() }
      for (const event of events) {
        if (event.status === 'dismissed') continue
        const from = Math.max(0, (event.suggested_start_sec - left) / span * width), to = Math.min(width, (event.suggested_end_sec - left) / span * width)
        context.fillStyle = event.start_source === 'ai_possession' ? '#2dd4bf18' : event.start_source === 'fallback' ? '#fbbf2415' : '#a78bfa18'
        if (to > from) context.fillRect(from, 15, to - from, 118)
      }
      context.strokeStyle = '#62c6d0'; context.lineWidth = 1.5
      if (waveform?.peaks.length) {
        for (let x = 0; x < width; x += 3) {
          const index = Math.floor((left + x / width * span) / waveform.sample_interval_sec)
          const step = Math.max(1, Math.ceil(span / width * 3 / waveform.sample_interval_sec))
          let peak = 0
          for (let i = index; i < Math.min(waveform.peaks.length, index + step); i++) peak = Math.max(peak, Math.abs(waveform.peaks[i]))
          const amplitude = Math.min(1, peak) * 55
          context.beginPath(); context.moveTo(x, 74 - amplitude); context.lineTo(x, 74 + amplitude); context.stroke()
        }
      } else { context.beginPath(); context.moveTo(0, 74); context.lineTo(width, 74); context.stroke() }
    }
    draw()
    const observer = new ResizeObserver(draw); if (canvas.current) observer.observe(canvas.current)
    return () => observer.disconnect()
  }, [waveform, events, left, span])
  function pointerTime(clientX: number) {
    const rect = track.current!.getBoundingClientRect()
    return Math.max(0, Math.min(duration, left + (clientX - rect.left) / rect.width * span))
  }
  function move(time: number) {
    if (drag.current === 'start') onRangeChange(...clampRange(Math.min(time, end - 0.1), end, duration))
    if (drag.current === 'end') onRangeChange(...clampRange(start, Math.max(time, start + 0.1), duration))
  }
  return <section className="timeline" aria-label="波形时间轴">
    <div className="timeline-toolbar"><strong>音频波形<span className="muted"> / {timeLabel(currentTime)}</span></strong><label className="inline-label">视窗<select aria-label="时间轴视窗" value={windowSize} onChange={e => { setWindowSize(Number(e.target.value)); setOffset(Math.max(0, currentTime - 10)) }}><option value={0}>全片</option><option value={60}>60 秒</option><option value={30}>30 秒</option></select></label></div>
    <div className="wave-track" ref={track} onPointerMove={e => { if (drag.current) move(pointerTime(e.clientX)) }} onPointerUp={e => { if (drag.current) { move(pointerTime(e.clientX)); drag.current = null } }} onPointerCancel={() => { drag.current = null }}>
      <canvas ref={canvas} aria-label="点击波形跳转播放位置" onClick={e => onSeek(pointerTime(e.clientX))} onDoubleClick={e => { const t = pointerTime(e.clientX); onRangeChange(...clampRange(t - 6, t + 3, duration)) }} />
      <div className="range-highlight" style={{ left: `${Math.max(0, percent(start))}%`, width: `${Math.max(0, Math.min(100, percent(end)) - Math.max(0, percent(start)))}%` }} />
      {events.filter(event => event.whistle_time_sec >= left && event.whistle_time_sec <= left + span).map(event => <button key={event.id} className={`whistle-marker ${selectedId === event.id ? 'active' : ''} ${event.status === 'dismissed' ? 'dismissed' : ''}`} style={{ left: `${percent(event.whistle_time_sec)}%` }} title={`哨声 ${timeLabel(event.whistle_time_sec)}`} aria-label={`选择哨声 ${timeLabel(event.whistle_time_sec)}`} aria-pressed={event.id === selectedId} onClick={() => onSelect(event)}><span /></button>)}
      {currentTime >= left && currentTime <= left + span && <div className="playhead" style={{ left: `${percent(currentTime)}%` }} />}
      {(['start', 'end'] as const).map((edge, index) => {
        const value = index ? end : start
        return value >= left && value <= left + span && <button key={edge} role="slider" aria-label={index ? '片段终点' : '片段起点'} aria-valuemin={0} aria-valuemax={duration} aria-valuenow={value} className="range-handle" style={{ left: `clamp(7px, ${percent(value)}%, calc(100% - 7px))` }} onPointerDown={e => { e.preventDefault(); drag.current = edge; e.currentTarget.setPointerCapture(e.pointerId) }} onKeyDown={e => {
          if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); drag.current = edge; move(value + (e.key === 'ArrowLeft' ? -0.1 : 0.1)); drag.current = null }
        }}>{index ? '出' : '入'}</button>
      })}
    </div>
    <div className="timeline-ruler">{Array.from({ length: 7 }, (_, i) => <span key={i}>{timeLabel(left + span * i / 6)}</span>)}</div>
    {span < duration && <input aria-label="时间轴平移" type="range" min={0} max={Math.max(0, duration - span)} step={0.1} value={left} onChange={e => setOffset(Number(e.target.value))} />}
    <p className="timeline-hint">点击波形定位 · 双击波形快速框选区间 · 点击哨声选择候选 · 拖动「入 / 出」调整区间{!waveform && ' · 当前素材暂无波形'}</p>
  </section>
}
