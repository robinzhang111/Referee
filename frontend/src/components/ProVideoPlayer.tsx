import { useEffect, useRef, useState, type ReactNode, type RefObject, type VideoHTMLAttributes } from 'react'
import { isReviewInput } from './ReviewShortcuts'

type Range = readonly [number, number]
type Props = VideoHTMLAttributes<HTMLVideoElement> & {
  videoRef: RefObject<HTMLVideoElement | null>
  fps?: number | null
  segment: Range
  boundPlayback?: boolean
  overlay?: ReactNode
}

export default function ProVideoPlayer({ videoRef, fps, segment, boundPlayback, overlay, onTimeUpdate, onLoadedMetadata, onPlay, onPause, ...props }: Props) {
  const [rate, setRate] = useState(1)
  const [loop, setLoop] = useState(false)
  const stepping = useRef(false)
  const available = Boolean(props.src)

  function step(direction: number) {
    const video = videoRef.current
    if (!available || !video || !Number.isFinite(video.duration)) return
    const frame = 1 / (fps && Number.isFinite(fps) && fps > 0 ? fps : 30)
    const [start, end] = boundPlayback ? segment : [0, video.duration]
    stepping.current = true
    video.pause()
    video.currentTime = Math.max(start, Math.min(end, video.duration, video.currentTime + direction * frame))
  }

  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      const dialog = document.querySelector('dialog[open]')
      if (!available || (dialog && !dialog.contains(videoRef.current)) || event.defaultPrevented ||
        event.isComposing || event.ctrlKey || event.metaKey || event.altKey || isReviewInput(event.target)) return
      if (event.key === ',' || event.key === '.') {
        event.preventDefault()
        step(event.key === ',' ? -1 : 1)
      } else if (event.key.toLowerCase() === 'l' && !event.repeat) {
        event.preventDefault()
        setLoop(value => !value)
      }
    }
    window.addEventListener('keydown', handle)
    return () => window.removeEventListener('keydown', handle)
  }, [available, videoRef, fps, segment, boundPlayback])

  function restart(video: HTMLVideoElement) {
    video.currentTime = segment[0]
    if (video.paused) void video.play().catch(() => {})
  }

  const [segmentStart, segmentEnd] = segment
  useEffect(() => {
    if (!loop || !available || segmentEnd <= segmentStart) return
    let frame: number
    function tick() {
      const video = videoRef.current
      if (video && !video.paused && !video.seeking && video.currentTime >= segmentEnd) restart(video)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [loop, available, segmentStart, segmentEnd, videoRef])

  return <div>
    <div className="video-picture"><video {...props} ref={videoRef} controls preload="metadata" onLoadedMetadata={event => {
      event.currentTarget.playbackRate = rate
      if (boundPlayback) event.currentTarget.currentTime = segment[0]
      onLoadedMetadata?.(event)
    }} onPlay={event => {
      stepping.current = false
      const video = event.currentTarget
      if ((loop || boundPlayback) && segmentEnd > segmentStart && (video.currentTime >= segmentEnd || video.currentTime < segmentStart)) video.currentTime = segmentStart
      onPlay?.(event)
    }} onPause={event => {
      const video = event.currentTarget
      if (boundPlayback && loop && !stepping.current && segmentEnd > segmentStart && video.currentTime >= segmentEnd) restart(video)
      onPause?.(event)
    }} onTimeUpdate={event => {
      const video = event.currentTarget
      if (loop && !video.paused && segment[1] > segment[0] && (video.currentTime >= segment[1] || video.currentTime < segment[0])) restart(video)
      else if (!loop && boundPlayback && !video.paused && video.currentTime >= segment[1]) {
        video.pause()
        video.currentTime = segment[0]
      }
      onTimeUpdate?.(event)
    }} onEnded={event => {
      if (loop && segment[1] > segment[0]) restart(event.currentTarget)
    }} />{overlay}</div>
    <div className="pro-video-controls">
      <label>倍速<select disabled={!available} value={rate} onChange={event => {
        const next = Number(event.target.value)
        setRate(next)
        if (videoRef.current) videoRef.current.playbackRate = next
      }}>{[0.25, 0.5, 0.75, 1, 1.5, 2].map(value => <option key={value} value={value}>{value}x</option>)}</select></label>
      <button type="button" disabled={!available} onClick={() => step(-1)}>上一帧 (,)</button>
      <button type="button" disabled={!available} onClick={() => step(1)}>下一帧 (.)</button>
      <button type="button" disabled={!available} className={loop ? 'primary' : undefined} aria-pressed={loop} onClick={() => setLoop(value => !value)}>片段循环 (L)</button>
    </div>
  </div>
}
