import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import {
  ChevronLeft, ChevronRight, Lock, Pause, Play, Radio, RotateCcw,
  SkipBack, SkipForward, Square, Trash2, Video, Volume2, VolumeX, Zap, ZoomIn, ZoomOut,
} from 'lucide-react'
import { clipURL, useMockMode } from '../api'
import { liveApi, subscribeLiveEvents } from '../api/live'
import { Alert } from '../components/ui'
import type {
  CaptureSourceMode, LiveClipOut, LiveDevicesOut, LiveStatusOut, LiveWhistleDetectedEvent,
} from '../types/api'

const FRAME_STEP_SEC = 1 / 30
const SPEEDS = [0.25, 0.5, 1.0] as const

const STATE_LABELS: Record<LiveStatusOut['state'], string> = {
  idle: '待机',
  starting: '启动中',
  running: '实时监控中',
  stopping: '停止中',
  error: '采集异常',
}

function formatSec(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '00:00.0'
  const mins = Math.floor(sec / 60)
  const rem = sec % 60
  return `${String(mins).padStart(2, '0')}:${rem.toFixed(1).padStart(4, '0')}`
}

export default function IrsPage() {
  const mock = useMockMode()
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const lockedRef = useRef(false)
  const dragRef = useRef<{ x: number; y: number; originX: number; originY: number } | null>(null)

  const [status, setStatus] = useState<LiveStatusOut>({
    state: 'idle',
    session_id: null,
    match_id: null,
    media_id: null,
    source_mode: 'synthetic',
    encoder: 'auto',
    record_full_match: false,
    buffered_sec: 0,
    uptime_sec: 0,
    clips_count: 0,
    last_whistle_at: null,
    error_message: null,
  })
  const [devices, setDevices] = useState<LiveDevicesOut>({
    video_devices: [],
    audio_devices: [],
    supports_rkmpp: false,
  })
  const [clips, setClips] = useState<LiveClipOut[]>([])
  const [activeClipId, setActiveClipId] = useState<string | null>(null)
  const [sseConnected, setSseConnected] = useState(false)
  const [incomingWhistle, setIncomingWhistle] = useState<LiveWhistleDetectedEvent | null>(null)

  // Capture form controls
  const [sourceMode, setSourceMode] = useState<CaptureSourceMode>('synthetic')
  const [videoDevice, setVideoDevice] = useState('')
  const [audioDevice, setAudioDevice] = useState('')
  const [recordFullMatch, setRecordFullMatch] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')

  // Replay & Review-Lock state
  const [locked, setLocked] = useState(false)
  const [pendingNewCount, setPendingNewCount] = useState(0)
  const [playbackRate, setPlaybackRate] = useState<number>(1.0)
  const [playing, setPlaying] = useState(true)
  const [muted, setMuted] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [zoomed, setZoomed] = useState(false)
  const [pan, setPan] = useState({ x: 0, y: 0 })

  useEffect(() => {
    lockedRef.current = locked
  }, [locked])

  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        const [st, dev, clipList] = await Promise.all([
          liveApi.status(),
          liveApi.devices(),
          liveApi.clips(),
        ])
        if (!alive) return
        setStatus(st)
        setDevices(dev)
        setClips(clipList.items)
        if (clipList.items.length > 0) {
          setActiveClipId(prev => prev ?? clipList.items[0].id)
        }
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : '无法加载实时 IRS 状态')
      }
    })()

    const unsubscribe = subscribeLiveEvents({
      onConnectionChange: setSseConnected,
      onStatus: next => setStatus(next),
      onWhistleDetected: evt => setIncomingWhistle(evt),
      onClipReady: clip => {
        setIncomingWhistle(null)
        setClips(prev => [clip, ...prev.filter(item => item.id !== clip.id)])
        setStatus(prev => ({ ...prev, clips_count: Math.max(prev.clips_count + 1, 1), last_whistle_at: clip.created_at }))
        if (lockedRef.current) {
          setPendingNewCount(count => count + 1)
        } else {
          setActiveClipId(clip.id)
          setCurrentTime(0)
          setPlaying(true)
        }
      },
      onClipDismissed: dismissed => {
        setClips(prev => {
          const next = prev.filter(item => item.id !== dismissed.clip_id)
          setActiveClipId(current => (current === dismissed.clip_id ? (next[0]?.id ?? null) : current))
          return next
        })
      },
    })

    return () => {
      alive = false
      unsubscribe()
    }
  }, [mock])

  const activeIndex = useMemo(
    () => (activeClipId ? clips.findIndex(item => item.id === activeClipId) : -1),
    [clips, activeClipId],
  )
  const activeClip = activeIndex >= 0 ? clips[activeIndex] : (clips[0] ?? null)

  // Sync playbackRate to <video>
  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = playbackRate
    }
  }, [playbackRate, activeClip?.id])

  // Auto-play on activeClip change when unlocked
  useEffect(() => {
    const video = videoRef.current
    if (!video || !activeClip) return
    video.currentTime = 0
    video.playbackRate = playbackRate
    const maybePromise = video.play?.()
    if (maybePromise && typeof maybePromise.catch === 'function') {
      maybePromise.catch(() => { /* autoplay may be blocked in headless */ })
    }
    setPlaying(true)
  }, [activeClip?.id])

  function engageLock() {
    setLocked(true)
  }

  function returnToLiveMonitor() {
    setLocked(false)
    setPendingNewCount(0)
    setZoomed(false)
    setPan({ x: 0, y: 0 })
    setPlaybackRate(1.0)
    if (clips.length > 0) {
      setActiveClipId(clips[0].id)
    }
    const video = videoRef.current
    if (video) {
      video.playbackRate = 1.0
      video.currentTime = 0
      const p = video.play?.()
      if (p && typeof p.catch === 'function') p.catch(() => {})
    }
    setPlaying(true)
  }

  async function handleStartStop() {
    setBusy(true)
    setError('')
    setToast('')
    try {
      if (status.state === 'running' || status.state === 'starting') {
        const next = await liveApi.stop()
        setStatus(next)
      } else {
        const next = await liveApi.start({
          source_mode: sourceMode,
          video_device: videoDevice,
          audio_device: audioDevice,
          encoder: devices.supports_rkmpp ? 'h264_rkmpp' : 'auto',
          record_full_match: recordFullMatch,
        })
        setStatus(next)
        const list = await liveApi.clips(next.match_id)
        setClips(list.items)
        if (list.items.length > 0 && !lockedRef.current) {
          setActiveClipId(list.items[0].id)
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleManualTrigger() {
    setBusy(true)
    setError('')
    try {
      const clip = await liveApi.trigger({})
      setClips(prev => [clip, ...prev.filter(item => item.id !== clip.id)])
      if (!lockedRef.current) {
        setActiveClipId(clip.id)
      } else {
        setPendingNewCount(c => c + 1)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '手动打点失败')
    } finally {
      setBusy(false)
    }
  }

  function togglePlay() {
    const video = videoRef.current
    if (!video) return
    if (video.paused) {
      const p = video.play?.()
      if (p && typeof p.catch === 'function') p.catch(() => {})
      setPlaying(true)
    } else {
      video.pause?.()
      setPlaying(false)
      engageLock()
    }
  }

  function selectSpeed(speed: number) {
    setPlaybackRate(speed)
    if (videoRef.current) videoRef.current.playbackRate = speed
    if (speed !== 1.0) engageLock()
  }

  function stepFrame(deltaFrames: number) {
    const video = videoRef.current
    engageLock()
    if (!video) return
    video.pause?.()
    setPlaying(false)
    const maxDur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : (duration || 18)
    const nextTime = Math.max(0, Math.min(maxDur, (video.currentTime || currentTime) + deltaFrames * FRAME_STEP_SEC))
    video.currentTime = nextTime
    setCurrentTime(nextTime)
  }

  function handleScrub(nextTime: number) {
    engageLock()
    setCurrentTime(nextTime)
    if (videoRef.current) videoRef.current.currentTime = nextTime
  }

  function toggleZoom() {
    setZoomed(prev => {
      const next = !prev
      if (next) {
        engageLock()
      } else {
        setPan({ x: 0, y: 0 })
      }
      return next
    })
  }

  function handleStagePointerDown(e: PointerEvent<HTMLDivElement>) {
    if (!zoomed) return
    dragRef.current = { x: e.clientX, y: e.clientY, originX: pan.x, originY: pan.y }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  function handleStagePointerMove(e: PointerEvent<HTMLDivElement>) {
    if (!zoomed || !dragRef.current) return
    const dx = e.clientX - dragRef.current.x
    const dy = e.clientY - dragRef.current.y
    setPan({
      x: Math.max(-240, Math.min(240, dragRef.current.originX + dx)),
      y: Math.max(-160, Math.min(160, dragRef.current.originY + dy)),
    })
  }

  function handleStagePointerUp() {
    dragRef.current = null
  }

  function goOlderClip() {
    if (activeIndex < 0 || activeIndex >= clips.length - 1) return
    engageLock()
    setActiveClipId(clips[activeIndex + 1].id)
  }

  function goNewerClip() {
    if (activeIndex <= 0) return
    const nextIdx = activeIndex - 1
    setActiveClipId(clips[nextIdx].id)
    if (nextIdx === 0 && pendingNewCount > 0) {
      setPendingNewCount(0)
    }
  }

  async function handleDismissActive() {
    if (!activeClip) return
    setBusy(true)
    setError('')
    try {
      const res = await liveApi.dismissClip(activeClip.id)
      setClips(prev => {
        const next = prev.filter(item => item.id !== activeClip.id)
        setActiveClipId(next[0]?.id ?? null)
        return next
      })
      setToast(res.hard_negative_saved ? '已删除误报并保留难负样本音频' : '已删除误报片段')
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除误报失败')
    } finally {
      setBusy(false)
    }
  }

  const isRunning = status.state === 'running' || status.state === 'starting'
  const clipDuration = duration > 0 ? duration : (activeClip ? Math.max(0.1, activeClip.end_sec - activeClip.start_sec) : 18)

  return (
    <section className="irs-shell" aria-label="实时 IRS 即时回放大屏">
      {/* Top Live Bar */}
      <header className="irs-topbar">
        <div className="irs-status-cluster">
          <span className={`irs-state-pill state-${status.state}`} role="status">
            <Radio size={15} />
            <span>{STATE_LABELS[status.state]}</span>
          </span>
          <span className={`irs-sse-pill ${sseConnected ? 'online' : ''}`}>
            {sseConnected ? '推送已连接' : '推送重连中'}
          </span>
          <span className="irs-metric">缓存 {Math.round(status.buffered_sec)}s</span>
          <span className="irs-metric">已切 {clips.length} 声</span>
          {devices.supports_rkmpp && <span className="irs-metric irs-rkmpp">RKMPP 硬编就绪</span>}
        </div>

        <div className="irs-controls-cluster">
          <label className="irs-inline-field">
            <span>源</span>
            <select
              aria-label="采集源模式"
              value={sourceMode}
              disabled={isRunning}
              onChange={e => setSourceMode(e.target.value as CaptureSourceMode)}
            >
              <option value="synthetic">合成测试源</option>
              <option value="dshow">Windows DirectShow</option>
              <option value="v4l2">Linux V4L2</option>
              <option value="rtsp">RTSP 流</option>
              <option value="file">本地视频文件</option>
            </select>
          </label>

          {sourceMode !== 'synthetic' && (
            <input
              className="irs-device-input"
              aria-label="视频设备或流地址"
              value={videoDevice}
              disabled={isRunning}
              onChange={e => setVideoDevice(e.target.value)}
              placeholder={sourceMode === 'rtsp' ? 'rtsp://...' : '设备名或 /dev/video0'}
              list="irs-video-devices"
            />
          )}
          <datalist id="irs-video-devices">
            {devices.video_devices.map(dev => (
              <option key={dev.id} value={dev.id}>{dev.label}</option>
            ))}
          </datalist>

          {sourceMode !== 'synthetic' && sourceMode !== 'rtsp' && sourceMode !== 'file' && (
            <input
              className="irs-device-input"
              aria-label="音频设备"
              value={audioDevice}
              disabled={isRunning}
              onChange={e => setAudioDevice(e.target.value)}
              placeholder="麦克风设备名"
              list="irs-audio-devices"
            />
          )}
          <datalist id="irs-audio-devices">
            {devices.audio_devices.map(dev => (
              <option key={dev.id} value={dev.id}>{dev.label}</option>
            ))}
          </datalist>

          <label className="irs-checkbox">
            <input
              type="checkbox"
              checked={recordFullMatch}
              disabled={isRunning}
              onChange={e => setRecordFullMatch(e.target.checked)}
            />
            <span>同时录整场</span>
          </label>

          <button
            type="button"
            className={isRunning ? 'irs-btn-stop' : 'primary irs-btn-start'}
            disabled={busy}
            onClick={() => void handleStartStop()}
          >
            {isRunning ? <><Square size={15} /><span>停止监听</span></> : <><Video size={15} /><span>开始实时监听</span></>}
          </button>

          <button
            type="button"
            className="irs-btn-trigger"
            disabled={busy || !isRunning}
            onClick={() => void handleManualTrigger()}
          >
            <Zap size={15} />
            <span>手动打点</span>
          </button>
        </div>
      </header>

      <Alert message={error || status.error_message || ''} />
      {toast && <div className="notice irs-toast" role="status">{toast}</div>}

      {/* Review-Lock & Incoming Whistle Banners */}
      {(locked || pendingNewCount > 0 || incomingWhistle) && (
        <div className="irs-banner-row">
          {locked && (
            <div className="irs-lock-banner" role="status">
              <Lock size={16} />
              <span>研判锁定中 · 新哨声仅后台入库，不打断当前回看</span>
              <button type="button" className="primary irs-return-btn" onClick={returnToLiveMonitor}>
                <RotateCcw size={15} />
                <span>返回实时监控</span>
              </button>
            </div>
          )}
          {pendingNewCount > 0 && (
            <button type="button" className="irs-new-pill" onClick={returnToLiveMonitor}>
              新哨声已入库（+{pendingNewCount}）· 点击查看最新
            </button>
          )}
          {incomingWhistle && (
            <span className="irs-detecting-pill" role="status">
              检测到哨声（{formatSec(incomingWhistle.whistle_time_sec)}），正在 0.3s 瞬切...
            </span>
          )}
        </div>
      )}

      {/* Main Layout: Replay Stage + Recent Whistle Rail */}
      <div className="irs-body">
        <div className="irs-stage-col">
          <div
            className={`irs-video-stage ${zoomed ? 'zoomed' : ''}`}
            onPointerDown={handleStagePointerDown}
            onPointerMove={handleStagePointerMove}
            onPointerUp={handleStagePointerUp}
            onPointerCancel={handleStagePointerUp}
            onDoubleClick={() => { if (zoomed) { setZoomed(false); setPan({ x: 0, y: 0 }) } }}
          >
            {activeClip ? (
              <>
                <div
                  className="irs-video-transform"
                  data-zoom={zoomed ? '2' : '1'}
                  style={{
                    transform: zoomed ? `scale(2) translate(${pan.x / 2}px, ${pan.y / 2}px)` : 'scale(1)',
                  }}
                >
                  <video
                    ref={videoRef}
                    key={activeClip.id}
                    src={clipURL(activeClip)}
                    loop
                    playsInline
                    muted={muted}
                    onTimeUpdate={e => setCurrentTime(e.currentTarget.currentTime)}
                    onLoadedMetadata={e => {
                      const dur = e.currentTarget.duration
                      if (Number.isFinite(dur) && dur > 0) setDuration(dur)
                      e.currentTarget.playbackRate = playbackRate
                    }}
                    onPlay={() => setPlaying(true)}
                    onPause={() => setPlaying(false)}
                  />
                </div>
                <div className="irs-stage-overlay">
                  <span className="irs-clip-badge">
                    {activeClip.title || '实时哨声片段'}
                    {activeClip.confidence !== null && ` · 置信度 ${(activeClip.confidence * 100).toFixed(0)}%`}
                  </span>
                  <span className="irs-time-badge">
                    {formatSec(currentTime)} / {formatSec(clipDuration)} · {playbackRate}x{zoomed ? ' · 2x放大' : ''}
                  </span>
                </div>
              </>
            ) : (
              <div className="irs-empty-stage">
                <Radio size={40} />
                <p>{isRunning ? '正在实时听哨，吹哨后 3 秒内自动弹出回放...' : '点击右上角「开始实时监听」启动场边 IRS 实时回放'}</p>
              </div>
            )}
          </div>

          {/* Touch Scrubber */}
          <div className="irs-scrubber-bar">
            <span className="irs-scrubber-time">{formatSec(currentTime)}</span>
            <input
              type="range"
              aria-label="回放进度条"
              className="irs-scrubber"
              min={0}
              max={clipDuration}
              step={0.05}
              disabled={!activeClip}
              value={Math.min(currentTime, clipDuration)}
              onChange={e => handleScrub(Number(e.target.value))}
            />
            <span className="irs-scrubber-time">{formatSec(clipDuration)}</span>
          </div>

          {/* Large Touch Action Dock */}
          <div className="irs-touch-dock" role="toolbar" aria-label="极速触控回放栏">
            <button type="button" className="irs-dock-btn" disabled={!activeClip} onClick={togglePlay}>
              {playing ? <Pause size={20} /> : <Play size={20} />}
              <span>{playing ? '暂停' : '播放'}</span>
            </button>

            <div className="irs-speed-group" role="group" aria-label="慢放倍速">
              {SPEEDS.map(speed => (
                <button
                  key={speed}
                  type="button"
                  className={`irs-dock-btn ${playbackRate === speed ? 'active' : ''}`}
                  disabled={!activeClip}
                  onClick={() => selectSpeed(speed)}
                >
                  {speed.toFixed(speed === 1 ? 1 : 2)}x
                </button>
              ))}
            </div>

            <button type="button" className="irs-dock-btn" disabled={!activeClip} onClick={() => stepFrame(-1)}>
              <ChevronLeft size={20} />
              <span>上一帧</span>
            </button>
            <button type="button" className="irs-dock-btn" disabled={!activeClip} onClick={() => stepFrame(1)}>
              <ChevronRight size={20} />
              <span>下一帧</span>
            </button>

            <button
              type="button"
              className={`irs-dock-btn ${zoomed ? 'active' : ''}`}
              disabled={!activeClip}
              onClick={toggleZoom}
            >
              {zoomed ? <ZoomOut size={20} /> : <ZoomIn size={20} />}
              <span>{zoomed ? '还原 1x' : '2x 放大'}</span>
            </button>

            <button
              type="button"
              className="irs-dock-btn"
              disabled={!activeClip || activeIndex >= clips.length - 1}
              onClick={goOlderClip}
            >
              <SkipBack size={20} />
              <span>上一声哨</span>
            </button>
            <button
              type="button"
              className="irs-dock-btn"
              disabled={!activeClip || activeIndex <= 0}
              onClick={goNewerClip}
            >
              <SkipForward size={20} />
              <span>下一声哨</span>
            </button>

            <button
              type="button"
              className="irs-dock-btn"
              disabled={!activeClip}
              onClick={() => setMuted(m => !m)}
              aria-label={muted ? '取消静音' : '静音'}
            >
              {muted ? <VolumeX size={20} /> : <Volume2 size={20} />}
              <span>{muted ? '已静音' : '声音'}</span>
            </button>

            <button
              type="button"
              className="irs-dock-btn irs-dock-danger"
              disabled={!activeClip || busy}
              onClick={() => void handleDismissActive()}
            >
              <Trash2 size={20} />
              <span>误报一键删</span>
            </button>
          </div>
        </div>

        {/* Recent Whistles Queue */}
        <aside className="irs-rail" aria-label="本场实时哨声队列">
          <div className="irs-rail-header">
            <h3>实时哨声队列</h3>
            <span>{clips.length} 条</span>
          </div>
          {clips.length === 0 ? (
            <p className="muted irs-rail-empty">暂无实时切片</p>
          ) : (
            <ul className="irs-rail-list">
              {clips.map((clip, idx) => (
                <li key={clip.id}>
                  <button
                    type="button"
                    className={`irs-rail-item ${activeClip?.id === clip.id ? 'active' : ''}`}
                    onClick={() => {
                      if (idx > 0) engageLock()
                      setActiveClipId(clip.id)
                    }}
                  >
                    <div className="irs-rail-title">
                      <span>{clip.title || `哨声 #${clips.length - idx}`}</span>
                      {idx === 0 && <span className="irs-latest-tag">最新</span>}
                    </div>
                    <div className="irs-rail-meta">
                      <span>{clip.is_manual_trigger ? '手动打点' : 'AI 听哨'}</span>
                      <span>{(clip.end_sec - clip.start_sec).toFixed(1)}s</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </section>
  )
}
