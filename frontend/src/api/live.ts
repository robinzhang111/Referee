import type * as T from '../types/api'
import { fetchRequest, queryString } from './client'
import { isMockMode } from './index'

export interface LiveEventHandlers {
  onStatus?: (status: T.LiveStatusOut) => void
  onWhistleDetected?: (event: T.LiveWhistleDetectedEvent) => void
  onClipReady?: (clip: T.LiveClipOut) => void
  onClipDismissed?: (dismissed: T.LiveDismissOut) => void
  onHeartbeat?: (payload: { ts: string }) => void
  onConnectionChange?: (connected: boolean) => void
}

type MockLiveEvent =
  | { type: 'status'; data: T.LiveStatusOut }
  | { type: 'whistle_detected'; data: T.LiveWhistleDetectedEvent }
  | { type: 'clip_ready'; data: T.LiveClipOut }
  | { type: 'clip_dismissed'; data: T.LiveDismissOut }
  | { type: 'heartbeat'; data: { ts: string } }

let mockSeq = 1
let mockStatus: T.LiveStatusOut = {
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
}
let mockClips: T.LiveClipOut[] = []
const mockSubscribers = new Set<(event: MockLiveEvent) => void>()

export function resetMockLiveState() {
  mockSeq = 1
  mockStatus = {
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
  }
  mockClips = []
}

export function emitMockLiveEvent(event: MockLiveEvent) {
  if (event.type === 'clip_ready') {
    mockClips = [event.data, ...mockClips.filter(item => item.id !== event.data.id)]
    mockStatus = {
      ...mockStatus,
      clips_count: mockClips.length,
      last_whistle_at: event.data.created_at,
    }
  } else if (event.type === 'clip_dismissed') {
    mockClips = mockClips.filter(item => item.id !== event.data.clip_id)
    mockStatus = { ...mockStatus, clips_count: mockClips.length }
  } else if (event.type === 'status') {
    mockStatus = event.data
  }
  mockSubscribers.forEach(listener => listener(event))
}

function makeMockClip(title: string, isManual: boolean): T.LiveClipOut {
  const index = mockSeq++
  const now = new Date().toISOString()
  const whistleSec = index * 18
  return {
    id: `live-clip-${index}`,
    match_id: mockStatus.match_id ?? 'live-match-1',
    media_id: mockStatus.media_id ?? 'live-media-1',
    whistle_event_id: `live-evt-${index}`,
    title: title || (isManual ? `手动打点 #${index}` : `实时哨声 #${index}`),
    start_sec: Math.max(0, whistleSec - 15),
    end_sec: whistleSec + 3,
    status: 'ready',
    created_at: now,
    filename: `live_clip_${index}.mp4`,
    stream_url: `/mock-live-clip-${index}.mp4`,
    download_url: `/mock-live-clip-${index}.mp4`,
    thumbnail_url: '/court.svg',
    review: null,
    whistle_time_sec: whistleSec,
    confidence: isManual ? null : 0.92,
    is_manual_trigger: isManual,
  }
}

export const liveApi = {
  async status(): Promise<T.LiveStatusOut> {
    if (isMockMode()) return { ...mockStatus }
    return fetchRequest<T.LiveStatusOut>('/live/status')
  },
  async devices(): Promise<T.LiveDevicesOut> {
    if (isMockMode()) {
      return {
        video_devices: [{ id: 'synthetic', label: '离线合成测试源 (Synthetic)', backend: 'synthetic' }],
        audio_devices: [{ id: 'synthetic', label: '合成哨声音频流', backend: 'synthetic' }],
        supports_rkmpp: false,
      }
    }
    return fetchRequest<T.LiveDevicesOut>('/live/devices')
  },
  async start(payload: T.LiveStartInput): Promise<T.LiveStatusOut> {
    if (isMockMode()) {
      mockStatus = {
        state: 'running',
        session_id: 'mock-live-session',
        match_id: payload.match_id ?? 'live-match-1',
        media_id: 'live-media-1',
        source_mode: payload.source_mode ?? 'synthetic',
        encoder: payload.encoder ?? 'auto',
        record_full_match: Boolean(payload.record_full_match),
        buffered_sec: 18,
        uptime_sec: 18,
        clips_count: mockClips.length,
        last_whistle_at: mockStatus.last_whistle_at,
        error_message: null,
      }
      emitMockLiveEvent({ type: 'status', data: { ...mockStatus } })
      return { ...mockStatus }
    }
    return fetchRequest<T.LiveStatusOut>('/live/start', { method: 'POST', body: JSON.stringify(payload) })
  },
  async stop(): Promise<T.LiveStatusOut> {
    if (isMockMode()) {
      mockStatus = { ...mockStatus, state: 'idle', session_id: null, buffered_sec: 0, uptime_sec: 0 }
      emitMockLiveEvent({ type: 'status', data: { ...mockStatus } })
      return { ...mockStatus }
    }
    return fetchRequest<T.LiveStatusOut>('/live/stop', { method: 'POST' })
  },
  async trigger(payload: T.LiveTriggerInput = {}): Promise<T.LiveClipOut> {
    if (isMockMode()) {
      const clip = makeMockClip(payload.title ?? '', true)
      emitMockLiveEvent({ type: 'clip_ready', data: clip })
      return clip
    }
    return fetchRequest<T.LiveClipOut>('/live/trigger', { method: 'POST', body: JSON.stringify(payload) })
  },
  async clips(matchId?: string | null): Promise<T.LiveClipList> {
    if (isMockMode()) {
      return { match_id: matchId ?? mockStatus.match_id, items: [...mockClips] }
    }
    return fetchRequest<T.LiveClipList>(`/live/clips${queryString({ match_id: matchId || undefined })}`)
  },
  async dismissClip(clipId: string): Promise<T.LiveDismissOut> {
    if (isMockMode()) {
      const target = mockClips.find(item => item.id === clipId)
      const result: T.LiveDismissOut = {
        clip_id: clipId,
        whistle_event_id: target?.whistle_event_id ?? null,
        hard_negative_saved: true,
        hard_negative_path: `live_hard_negatives/${clipId}.wav`,
      }
      emitMockLiveEvent({ type: 'clip_dismissed', data: result })
      return result
    }
    return fetchRequest<T.LiveDismissOut>(`/live/clips/${encodeURIComponent(clipId)}/dismiss`, { method: 'POST' })
  },
}

export function subscribeLiveEvents(handlers: LiveEventHandlers): () => void {
  if (isMockMode()) {
    const listener = (event: MockLiveEvent) => {
      if (event.type === 'status') handlers.onStatus?.(event.data)
      else if (event.type === 'whistle_detected') handlers.onWhistleDetected?.(event.data)
      else if (event.type === 'clip_ready') handlers.onClipReady?.(event.data)
      else if (event.type === 'clip_dismissed') handlers.onClipDismissed?.(event.data)
      else if (event.type === 'heartbeat') handlers.onHeartbeat?.(event.data)
    }
    mockSubscribers.add(listener)
    handlers.onConnectionChange?.(true)
    handlers.onStatus?.({ ...mockStatus })
    return () => {
      mockSubscribers.delete(listener)
      handlers.onConnectionChange?.(false)
    }
  }

  const source = new EventSource('/api/live/events')
  let closed = false

  const safeParse = <D,>(raw: string, cb?: (data: D) => void) => {
    if (closed || !cb) return
    try {
      cb(JSON.parse(raw) as D)
    } catch {
      /* ignore malformed frame */
    }
  }

  source.onopen = () => {
    if (!closed) handlers.onConnectionChange?.(true)
  }
  source.onerror = () => {
    if (!closed) handlers.onConnectionChange?.(false)
  }

  source.addEventListener('status', e => safeParse<T.LiveStatusOut>((e as MessageEvent).data, handlers.onStatus))
  source.addEventListener('whistle_detected', e =>
    safeParse<T.LiveWhistleDetectedEvent>((e as MessageEvent).data, handlers.onWhistleDetected),
  )
  source.addEventListener('clip_ready', e => safeParse<T.LiveClipOut>((e as MessageEvent).data, handlers.onClipReady))
  source.addEventListener('clip_dismissed', e =>
    safeParse<T.LiveDismissOut>((e as MessageEvent).data, handlers.onClipDismissed),
  )
  source.addEventListener('heartbeat', e => safeParse<{ ts: string }>((e as MessageEvent).data, handlers.onHeartbeat))

  return () => {
    closed = true
    source.close()
    handlers.onConnectionChange?.(false)
  }
}
