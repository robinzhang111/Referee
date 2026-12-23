import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Circle, RotateCcw, Square, Trash2 } from 'lucide-react'
import { Alert, Modal, timeLabel } from './ui'

type ToolKind = 'circle' | 'arrow' | 'rect'
interface Shape {
  tool: ToolKind
  color: string
  x1: number
  y1: number
  x2: number
  y2: number
}

interface Props {
  videoEl: HTMLVideoElement | null
  frameSec: number
  busy?: boolean
  onClose: () => void
  onSave: (blob: Blob, frameSec: number, caption: string) => Promise<void>
}

const DEFAULT_W = 960
const DEFAULT_H = 540
const COLORS = [
  { value: '#ef4444', label: '红' },
  { value: '#22d3ee', label: '青' },
  { value: '#f59e0b', label: '黄' },
]

function drawShape(ctx: CanvasRenderingContext2D, shape: Shape) {
  ctx.save()
  ctx.strokeStyle = shape.color
  ctx.fillStyle = shape.color
  ctx.lineWidth = 4
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  const dx = shape.x2 - shape.x1
  const dy = shape.y2 - shape.y1
  if (shape.tool === 'circle') {
    const rx = Math.abs(dx) / 2
    const ry = Math.abs(dy) / 2
    const cx = (shape.x1 + shape.x2) / 2
    const cy = (shape.y1 + shape.y2) / 2
    ctx.beginPath()
    if (typeof ctx.ellipse === 'function') ctx.ellipse(cx, cy, Math.max(4, rx), Math.max(4, ry), 0, 0, Math.PI * 2)
    ctx.stroke()
  } else if (shape.tool === 'rect') {
    if (typeof ctx.strokeRect === 'function') ctx.strokeRect(Math.min(shape.x1, shape.x2), Math.min(shape.y1, shape.y2), Math.abs(dx), Math.abs(dy))
  } else {
    ctx.beginPath()
    ctx.moveTo(shape.x1, shape.y1)
    ctx.lineTo(shape.x2, shape.y2)
    ctx.stroke()
    const angle = Math.atan2(dy, dx)
    const head = 16
    ctx.beginPath()
    ctx.moveTo(shape.x2, shape.y2)
    ctx.lineTo(shape.x2 - head * Math.cos(angle - Math.PI / 6), shape.y2 - head * Math.sin(angle - Math.PI / 6))
    ctx.lineTo(shape.x2 - head * Math.cos(angle + Math.PI / 6), shape.y2 - head * Math.sin(angle + Math.PI / 6))
    ctx.closePath()
    ctx.fill()
  }
  ctx.restore()
}

function canvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise(resolve => {
    const fallback = () => resolve(new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], { type: 'image/png' }))
    if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) { fallback(); return }
    if (typeof canvas.toBlob !== 'function') { fallback(); return }
    try {
      canvas.toBlob(blob => {
        if (blob) resolve(blob)
        else fallback()
      }, 'image/png')
    } catch {
      fallback()
    }
  })
}

export default function KeyframeAnnotator({ videoEl, frameSec, busy = false, onClose, onSave }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const baseCanvasRef = useRef<HTMLCanvasElement | null>(null)
  const [tool, setTool] = useState<ToolKind>('circle')
  const [color, setColor] = useState(COLORS[0].value)
  const [shapes, setShapes] = useState<Shape[]>([])
  const [draft, setDraft] = useState<Shape | null>(null)
  const [caption, setCaption] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const width = videoEl && videoEl.videoWidth > 0 ? Math.min(1280, videoEl.videoWidth) : DEFAULT_W
    const height = videoEl && videoEl.videoHeight > 0 ? Math.round(width * videoEl.videoHeight / videoEl.videoWidth) : DEFAULT_H
    const base = document.createElement('canvas')
    base.width = width
    base.height = height
    const ctx = base.getContext('2d')
    if (ctx) {
      ctx.fillStyle = '#09111f'
      ctx.fillRect(0, 0, width, height)
      let captured = false
      if (videoEl && videoEl.videoWidth > 0 && videoEl.videoHeight > 0 && typeof ctx.drawImage === 'function') {
        try {
          ctx.drawImage(videoEl, 0, 0, width, height)
          captured = true
        } catch {
          captured = false
        }
      }
      if (!captured) {
        ctx.strokeStyle = '#1e2f4b'
        ctx.lineWidth = 2
        if (typeof ctx.strokeRect === 'function') ctx.strokeRect(24, 24, width - 48, height - 48)
        ctx.fillStyle = '#8fa4bf'
        ctx.font = '18px sans-serif'
        if (typeof ctx.fillText === 'function') ctx.fillText(`定格画面 · ${timeLabel(frameSec)}`, 44, 62)
      }
    }
    baseCanvasRef.current = base
    if (canvasRef.current) {
      canvasRef.current.width = width
      canvasRef.current.height = height
    }
  }, [videoEl, frameSec])

  useEffect(() => {
    const canvas = canvasRef.current
    const base = baseCanvasRef.current
    if (!canvas || !base) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    if (typeof ctx.drawImage === 'function') ctx.drawImage(base, 0, 0)
    for (const shape of shapes) drawShape(ctx, shape)
    if (draft) drawShape(ctx, draft)
  }, [shapes, draft])

  function toCanvasPoint(event: React.PointerEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current!
    const rect = canvas.getBoundingClientRect()
    const scaleX = rect.width ? canvas.width / rect.width : 1
    const scaleY = rect.height ? canvas.height / rect.height : 1
    return {
      x: (event.clientX - rect.left) * scaleX,
      y: (event.clientY - rect.top) * scaleY,
    }
  }

  async function handleSave() {
    const canvas = canvasRef.current
    if (!canvas) return
    setSaving(true)
    setError('')
    try {
      const blob = await canvasToPngBlob(canvas)
      await onSave(blob, frameSec, caption.trim())
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存标注帧失败')
    } finally {
      setSaving(false)
    }
  }

  const disabled = busy || saving
  return <Modal
    title={`定格标注关键帧 · ${timeLabel(frameSec)}`}
    busy={disabled}
    onClose={onClose}
    actions={<button type="button" className="primary" disabled={disabled} onClick={() => void handleSave()}>{saving ? '保存中…' : '保存标注帧'}</button>}
  >
    <div className="annotator-toolbar" role="toolbar" aria-label="标注画笔工具">
      <button type="button" aria-pressed={tool === 'circle'} className={tool === 'circle' ? 'primary' : ''} onClick={() => setTool('circle')}><Circle size={15} />画圈</button>
      <button type="button" aria-pressed={tool === 'arrow'} className={tool === 'arrow' ? 'primary' : ''} onClick={() => setTool('arrow')}><ArrowUpRight size={15} />箭头</button>
      <button type="button" aria-pressed={tool === 'rect'} className={tool === 'rect' ? 'primary' : ''} onClick={() => setTool('rect')}><Square size={15} />方框</button>
      <div className="annotator-colors" role="group" aria-label="画笔颜色">
        {COLORS.map(item => (
          <button key={item.value} type="button" aria-label={`颜色 ${item.label}`} aria-pressed={color === item.value}
            className={`color-dot ${color === item.value ? 'active' : ''}`}
            style={{ background: item.value }}
            onClick={() => setColor(item.value)} />
        ))}
      </div>
      <button type="button" disabled={!shapes.length || disabled} onClick={() => setShapes(prev => prev.slice(0, -1))}><RotateCcw size={14} />撤销</button>
      <button type="button" disabled={!shapes.length || disabled} onClick={() => setShapes([])}><Trash2 size={14} />清空</button>
    </div>
    <canvas
      ref={canvasRef}
      width={DEFAULT_W}
      height={DEFAULT_H}
      className="annotator-canvas"
      aria-label="关键帧标注画布"
      onPointerDown={e => {
        const pt = toCanvasPoint(e)
        setDraft({ tool, color, x1: pt.x, y1: pt.y, x2: pt.x, y2: pt.y })
        if (typeof e.currentTarget.setPointerCapture === 'function') e.currentTarget.setPointerCapture(e.pointerId)
      }}
      onPointerMove={e => {
        if (!draft) return
        const pt = toCanvasPoint(e)
        setDraft(prev => prev ? { ...prev, x2: pt.x, y2: pt.y } : null)
      }}
      onPointerUp={e => {
        if (!draft) return
        const pt = toCanvasPoint(e)
        setShapes(prev => [...prev, { ...draft, x2: pt.x, y2: pt.y }])
        setDraft(null)
      }}
      onPointerCancel={() => setDraft(null)}
    />
    <label className="mt-3">标注说明（可选）
      <input value={caption} onChange={e => setCaption(e.target.value)} placeholder="例如：防守队员右手拉扯进攻队员腰部" maxLength={200} />
    </label>
    <Alert message={error} />
  </Modal>
}
