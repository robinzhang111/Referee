import { useRef, useState, type PointerEvent, type RefObject } from 'react'
import type { TableZone } from '../types/api'

export default function TableZonePicker({ videoRef, enabled, value, onChange }: {
  videoRef: RefObject<HTMLVideoElement | null>
  enabled: boolean
  value?: TableZone
  onChange: (value: TableZone) => void
}) {
  const anchor = useRef<{ id: number; x: number; y: number }>(null)
  const [draft, setDraft] = useState<TableZone>()
  const zone = draft ?? value

  function position(event: PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    const video = videoRef.current
    if (!rect.width || !rect.height || !video?.videoWidth || !video.videoHeight) return
    const scale = Math.min(rect.width / video.videoWidth, rect.height / video.videoHeight)
    const width = video.videoWidth * scale, height = video.videoHeight * scale
    const x = (event.clientX - rect.left - (rect.width - width) / 2) / width
    const y = (event.clientY - rect.top - (rect.height - height) / 2) / height
    return { x, y }
  }
  function rectangle(event: PointerEvent<HTMLDivElement>): TableZone | undefined {
    const start = anchor.current, end = position(event)
    if (!start || start.id !== event.pointerId || !end) return
    const x = Math.max(0, Math.min(1, end.x)), y = Math.max(0, Math.min(1, end.y))
    return [Math.min(x, start.x), Math.min(y, start.y), Math.max(x, start.x), Math.max(y, start.y)]
  }
  const video = videoRef.current
  const aspectRatio = video?.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : undefined
  return <div role="region" aria-label="记录台框选画面" className={`table-zone-overlay ${enabled ? 'active' : ''}`}
    onPointerDown={event => {
      const point = position(event)
      if (!enabled || event.button !== 0 || anchor.current || !point || point.x < 0 || point.x > 1 || point.y < 0 || point.y > 1) return
      event.currentTarget.setPointerCapture(event.pointerId)
      anchor.current = { id: event.pointerId, ...point }
    }} onPointerMove={event => {
      const box = rectangle(event)
      if (box) setDraft(box)
    }} onPointerUp={event => {
      const box = rectangle(event)
      if (box && box[2] - box[0] >= 0.005 && box[3] - box[1] >= 0.005) onChange(box)
      anchor.current = null
      setDraft(undefined)
    }} onLostPointerCapture={() => { anchor.current = null; setDraft(undefined) }}>
    {zone && aspectRatio && <div className="table-zone-picture" style={{ aspectRatio, width: `min(100cqw, ${aspectRatio * 100}cqh)` }}>
      <div className="table-zone-box" style={{ left: `${zone[0] * 100}%`, top: `${zone[1] * 100}%`, width: `${(zone[2] - zone[0]) * 100}%`, height: `${(zone[3] - zone[1]) * 100}%` }} />
    </div>}
  </div>
}
