import { useEffect, useRef, useState } from 'react'

export const isScoresheetImage = (name: string) => /\.(png|jpe?g|webp)$/i.test(name)

export default function ScoresheetLightbox({ src, title, onClose }: { src: string; title: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), viewport = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const [scale, setScale] = useState(100)
  const [offset, setOffset] = useState({ x: 0, y: 0 })
  const [failed, setFailed] = useState(false)
  const zoom = (delta: number) => setScale(value => Math.max(50, Math.min(400, value + delta)))
  useEffect(() => {
    const element = dialog.current!, surface = viewport.current!
    function wheel(event: WheelEvent) {
      event.preventDefault()
      if (event.deltaY) zoom(event.deltaY < 0 ? 25 : -25)
    }
    element.showModal()
    element.querySelector('button')?.focus()
    surface.addEventListener('wheel', wheel, { passive: false })
    return () => { surface.removeEventListener('wheel', wheel); element.close() }
  }, [])
  return <dialog ref={dialog} className="scoresheet-lightbox" aria-label={title} onCancel={event => { event.preventDefault(); onClose() }}>
    <div className="lightbox-tools">
      <strong>{title}</strong><button onClick={onClose}>关闭</button>
      <button aria-label="缩小" onClick={() => zoom(-25)} disabled={scale <= 50}>−</button>
      <output aria-label="缩放比例">{scale}%</output>
      <button aria-label="放大" onClick={() => zoom(25)} disabled={scale >= 400}>+</button>
      <button onClick={() => { setScale(100); setOffset({ x: 0, y: 0 }) }}>重置</button>
    </div>
    <div ref={viewport} className="lightbox-viewport" onPointerDown={event => {
      if (event.button !== 0 || !event.isPrimary) return
      event.currentTarget.setPointerCapture(event.pointerId)
      drag.current = { x: event.clientX, y: event.clientY }
    }} onPointerMove={event => {
      if (!drag.current || !event.isPrimary) return
      const dx = event.clientX - drag.current.x, dy = event.clientY - drag.current.y
      drag.current = { x: event.clientX, y: event.clientY }
      setOffset(value => ({ x: value.x + dx, y: value.y + dy }))
    }} onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }} onLostPointerCapture={() => { drag.current = null }}>
      {failed ? <p role="alert">无法加载记录表图片，可返回下载原文件。</p> : <img src={src} alt="比赛记录表" draggable={false} onError={() => setFailed(true)} style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale / 100})` }} />}
    </div>
  </dialog>
}
