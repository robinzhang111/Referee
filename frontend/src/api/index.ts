import { useSyncExternalStore } from 'react'
import type * as T from '../types/api'
import { ApiError, detailMessage, fetchRequest, queryString, saveBlob } from './client'
import { mockRequest, mockSubscribe, mockUpload, mockExport, mockClipURL, mockExportPackage } from './mockData'

let mockMode = localStorage.getItem('referee-review-mock') === null
  ? import.meta.env.VITE_MOCK_API === '1' : localStorage.getItem('referee-review-mock') === '1'
const listeners = new Set<() => void>()
export function setMockMode(value: boolean) {
  mockMode = value
  localStorage.setItem('referee-review-mock', value ? '1' : '0')
  listeners.forEach(listener => listener())
}
export function useMockMode() {
  return useSyncExternalStore(callback => { listeners.add(callback); return () => listeners.delete(callback) }, () => mockMode)
}
export const isMockMode = () => mockMode
let reviewTagFromRoute: string | undefined
export function setReviewTagFromRoute(tagId?: string) { reviewTagFromRoute = tagId }
function request<T>(path: string, init?: RequestInit): Promise<T> {
  return mockMode ? mockRequest<T>(path, init) : fetchRequest<T>(path, init)
}
const json = (method: string, value: unknown): RequestInit => ({ method, body: JSON.stringify(value) })

export const api = {
  health: () => request<{ status: string; db_ready: boolean; version: string }>('/health'),
  backup: (target_dir: string) => request<{ backup_db_path: string; integrity: string; foreign_keys: string; sha256: string }>('/system/backup', json('POST', { target_dir })),
  storageSummary: () => request<T.StorageSummary>('/system/storage-summary'),
  backupFull: (target_dir: string, include_files: boolean) => request<T.FullBackupResult>('/system/backup-full', json('POST', { target_dir, include_files })),
  orphans: () => request<T.OrphanReport>('/system/orphans'),
  cleanOrphans: (relative_paths: string[]) => request<{ deleted_count: number; freed_bytes: number }>('/system/orphans/clean', json('POST', { confirm: true, relative_paths })),
  models: () => request<{ items: T.ModelStatus[] }>('/system/models'),
  uploadModel: (slot: T.ModelSlot, model: File, meta?: File) => {
    const body = new FormData()
    body.set('slot', slot)
    body.set('model_file', model)
    if (meta) body.set('meta_file', meta)
    return request<unknown>('/system/models/upload', { method: 'POST', body })
  },
  legacyImport: (legacy_dir: string, dry_run: boolean) => request<Record<string, unknown>>('/system/legacy-import', json('POST', { legacy_dir, dry_run })),
  whistleDatasetPreview: () => request<T.WhistleDatasetPreview>('/system/whistle-dataset/preview'),
  batchReview: (data: T.BatchReviewInput) => request<{ updated_count: number; clip_ids: string[] }>('/reviews/batch', json('POST', data)),
  batchDeleteClips: (clip_ids: string[]) => request<{ deleted_count: number; deleted_ids: string[]; missing_ids: string[] }>('/clips/batch-delete', json('POST', { clip_ids })),
  tags: () => request<{ groups: T.TagGroup[] }>('/tags'),
  createTag: (name: string) => request<T.Tag>('/tags', json('POST', { group_name: '自定义', name })),
  deleteTag: (id: string) => request<void>(`/tags/${id}`, { method: 'DELETE' }),
  referees: (q = '') => request<{ items: T.Referee[] }>(`/referees${queryString({ q })}`),
  createReferee: (data: Pick<T.Referee, 'name' | 'level' | 'notes'>) => request<T.Referee>('/referees', json('POST', data)),
  updateReferee: (id: string, data: Pick<T.Referee, 'name' | 'level' | 'notes'>) => request<T.Referee>(`/referees/${id}`, json('PATCH', data)),
  deleteReferee: (id: string) => request<void>(`/referees/${id}`, { method: 'DELETE' }),
  matches: (filters: { q?: string; match_format?: string; match_date?: string; referee_id?: string } = {}) => request<{ items: T.MatchSummary[]; total: number }>(`/matches${queryString(filters)}`),
  match: (id: string) => request<T.MatchSummary>(`/matches/${id}`),
  createMatch: (data: T.MatchInput) => request<T.MatchSummary>('/matches', json('POST', data)),
  updateMatch: (id: string, data: Partial<T.MatchInput>) => request<T.MatchSummary>(`/matches/${id}`, json('PATCH', data)),
  deleteMatch: (id: string) => request<void>(`/matches/${id}`, { method: 'DELETE' }),
  media: (id: string) => request<{ items: T.MediaFileOut[] }>(`/matches/${id}/media`),
  linkMedia: (id: string, data: T.MediaLinkInput) => request<T.MediaUploadResponse>(`/matches/${id}/media/link`, json('POST', data)),
  pickLocalFile: (media_type: 'video' | 'audio' | 'scoresheet' | 'any' = 'video') => request<T.LocalFilePickResult>('/media/pick-local-file', json('POST', { media_type })),
  updateMedia: (id: string, data: Partial<Pick<T.MediaFileOut, 'display_name' | 'camera_label' | 'period_label' | 'notes'>>) => request<T.MediaFileOut>(`/media/${id}`, json('PATCH', data)),
  deleteMedia: (id: string) => request<void>(`/media/${id}`, { method: 'DELETE' }),
  waveform: (id: string) => request<T.Waveform>(`/media/${id}/waveform`),
  detectors: () => request<{ whistle: T.DetectorInfo[]; possession: T.DetectorInfo[]; reporting_end: T.DetectorInfo[] }>('/detectors'),
  runs: (id: string) => request<{ items: T.AnalysisRunOut[] }>(`/media/${id}/analysis-runs`),
  targetedWhistleSearch: (id: string, data: T.TargetedSearchInput) => request<T.TargetedSearchOut>(`/media/${id}/targeted-whistle-search`, json('POST', data)),
  refineBoundaries: (id: string, data: T.RefineBoundariesInput) => request<T.AnalysisRunOut>(`/media/${id}/refine-boundaries`, json('POST', data)),
  pipelineDefaults: () => request<T.PipelineDefaultsOut>('/system/pipeline-defaults'),
  savePipelineDefaults: (data: T.PipelineDefaults) => request<T.PipelineDefaultsOut>('/system/pipeline-defaults', json('PUT', data)),
  run: (id: string) => request<T.AnalysisRunOut>(`/analysis-runs/${id}`),
  startRun: (id: string, data: T.AnalysisInput) => request<T.AnalysisRunOut>(`/media/${id}/analysis-runs`, json('POST', data)),
  events: (id: string, filters: { run_id?: string; status?: string } = {}) => request<{ items: T.WhistleEventOut[] }>(`/media/${id}/whistle-events${queryString(filters)}`),
  markWhistle: (id: string, data: Pick<T.WhistleEventOut, 'whistle_time_sec' | 'suggested_start_sec' | 'suggested_end_sec' | 'end_offset_sec'>) => request<T.WhistleEventOut>(`/media/${id}/whistle-events`, json('POST', data)),
  updateEvent: (id: string, data: Partial<Pick<T.WhistleEventOut, 'suggested_start_sec' | 'suggested_end_sec' | 'status'>>) => request<T.WhistleEventOut>(`/whistle-events/${id}`, json('PATCH', data)),
  batchDismissEvents: (event_ids: string[]) => request<{ dismissed_count: number; deleted_clips_count: number; event_ids: string[]; missing_ids: string[] }>('/whistle-events/batch-dismiss', json('POST', { event_ids })),
  createClip: (data: T.ClipInput) => request<T.ClipOut>('/clips', json('POST', data)),
  mergeClips: (media_id: string, event_ids: string[], title?: string) => request<T.ClipOut>('/clips/merge', json('POST', { media_id, event_ids, ...(title ? { title } : {}) })),
  batchClips: (media_id: string, event_ids: string[]) => request<{ job_id: string; queued_count: number }>('/clips/batch', json('POST', { media_id, event_ids, skip_existing: true })),
  clips: (id: string) => request<{ items: T.ClipWithReviewOut[] }>(`/matches/${id}/clips`),
  clip: (id: string) => request<T.ClipWithReviewOut>(`/clips/${id}`),
  recutClip: (id: string, data: T.ClipRecutInput) => request<T.ClipRecutOut>(`/clips/${id}/recut`, json('PATCH', data)),
  deleteClip: (id: string) => request<void>(`/clips/${id}`, { method: 'DELETE' }),
  review: async (id: string): Promise<T.ReviewOut> => {
    try { return await request<T.ReviewOut>(`/clips/${id}/review`) }
    catch (error) {
      if (!(error instanceof ApiError) || error.status !== 404) throw error
      return { id: '', clip_id: id, review_status: 'unreviewed', call_result: '', whistle_referee_id: null, whistle_referee_name: null, summary: '', notes: '', tag_ids: [], tags: [], revision_count: 0, updated_at: '' }
    }
  },
  saveReview: (id: string, data: T.ReviewInput) => request<T.ReviewOut>(`/clips/${id}/review`, json('PUT', data)),
  revisions: (id: string) => request<{ items: T.ReviewRevision[] }>(`/clips/${id}/review/revisions`),
  keyframes: (clipId: string) => request<{ items: T.ClipKeyframeOut[] }>(`/clips/${clipId}/keyframes`),
  uploadKeyframe: (clipId: string, file: Blob, frameSec: number, caption: string) => {
    const form = new FormData()
    form.append('image', file, 'keyframe.png')
    form.append('frame_sec', String(frameSec))
    form.append('caption', caption)
    return request<T.ClipKeyframeOut>(`/clips/${clipId}/keyframes`, { method: 'POST', body: form })
  },
  deleteKeyframe: (clipId: string, keyframeId: string) => request<void>(`/clips/${clipId}/keyframes/${keyframeId}`, { method: 'DELETE' }),
  search: (filters: T.SearchFilters = {}) => request<T.SearchResult>(
    `/search/clips${queryString({ ...filters, tag_id: filters.tag_id ?? reviewTagFromRoute })}`,
  ),
  statsOverview: (filters: T.StatsFilters = {}) => request<T.StatsOverviewOut>(`/stats/overview${queryString(filters)}`),
  refereeStats: (id: string, filters: T.StatsDateRange = {}) => request<T.RefereeStatsOut>(
    `/stats/referees/${encodeURIComponent(id)}${queryString(filters)}`,
  ),
  analyzeClipWithAgent: (data: T.AgentAnalyzeRequest) => request<T.AgentAnalyzeResponse>('/agent/analyze-clip', json('POST', data)),
  agentTraces: (filters: { limit?: number; offset?: number; clip_id?: string; strategy_id?: string; status?: string } = {}) =>
    request<T.AgentTraceListResponse>(`/agent/traces${queryString(filters)}`),
  agentTrace: (traceId: string) => request<T.AgentAnalyzeResponse>(`/agent/traces/${encodeURIComponent(traceId)}`),
  runEvalHarness: (data: T.EvalHarnessRunRequest) => request<T.EvalHarnessRunDetail>('/eval-harness/run', json('POST', data)),
  evalHarnessRuns: (filters: { limit?: number; offset?: number } = {}) =>
    request<T.EvalHarnessRunListResponse>(`/eval-harness/runs${queryString(filters)}`),
  evalHarnessRun: (runId: string) => request<T.EvalHarnessRunDetail>(`/eval-harness/runs/${encodeURIComponent(runId)}`),
}

export function subscribeRun(id: string, onMessage: (progress: T.RunProgress) => void, onError: (message: string) => void): () => void {
  if (mockMode) return mockSubscribe(id, onMessage, onError)
  const source = new EventSource(`/api/analysis-runs/${encodeURIComponent(id)}/events-stream`)
  let closed = false
  function close() {
    if (closed) return
    closed = true; source.onmessage = null; source.onerror = null; source.close()
  }
  source.onmessage = message => {
    if (closed) return
    let data: T.RunProgress
    try {
      data = JSON.parse(message.data) as T.RunProgress
    } catch { close(); onError('任务进度数据无法解析，请重新加载任务。'); return }
    if (data.status === 'completed' || data.status === 'failed') close()
    onMessage(data)
  }
  source.onerror = () => { if (!closed) { close(); onError('任务进度连接中断，可重新加载任务查看状态。') } }
  return close
}

export async function uploadMedia(matchId: string, file: File, mediaType: T.MediaType | '', onProgress: (value: number) => void, options?: T.AutoUploadOptions): Promise<T.MediaUploadResponse> {
  if (mockMode) return mockUpload(matchId, file, mediaType, onProgress, options)
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api/matches/${matchId}/media/upload`)
    xhr.responseType = 'json'
    xhr.upload.onprogress = event => { if (event.lengthComputable) onProgress(event.loaded / event.total) }
    xhr.onload = () => xhr.status >= 200 && xhr.status < 300 ? resolve(xhr.response) : reject(new ApiError(xhr.status, detailMessage(xhr.response, '素材上传失败')))
    xhr.onerror = () => reject(new ApiError(0, '素材上传网络连接中断'))
    const form = new FormData(); form.append('file', file)
    if (mediaType) form.append('media_type', mediaType)
    if (options) {
      form.append('auto_process', String(options.auto_process))
      form.append('auto_clip', String(options.auto_clip))
    }
    xhr.send(form)
  })
}

export function mediaURL(media: T.MediaFileOut) { return media.stream_url || `/api/media/${media.id}/stream` }
export function clipURL(clip: T.ClipOut) { return clip.stream_url || (mockMode ? mockClipURL(clip) : `/api/clips/${clip.id}/stream`) }
export function clipDownloadURL(clip: T.ClipOut) { return clip.download_url || (mockMode ? mockClipURL(clip) : `/api/clips/${clip.id}/download`) }
export function clipThumbnailURL(clip: T.ClipOut) { return clip.thumbnail_url || (mockMode ? '/court.svg' : `/api/clips/${clip.id}/thumbnail`) }
export function matchReportURL(matchId: string, download = false) {
  return `/api/matches/${encodeURIComponent(matchId)}/report${download ? '?download=1' : ''}`
}
export function whistleDatasetExportURL() {
  return '/api/system/whistle-dataset/export'
}
export function exportReportURL({ page: _page, page_size: _pageSize, ...filters }: T.SearchFilters, download = false) {
  return `/api/export/report${queryString({ ...filters, tag_id: filters.tag_id ?? reviewTagFromRoute, ...(download ? { download: 1 } : {}) })}`
}
export async function exportReviews(format: 'json' | 'csv', filters: Pick<T.SearchFilters, 'match_id' | 'tag_id' | 'review_status'>) {
  filters = { ...filters, tag_id: filters.tag_id ?? reviewTagFromRoute }
  if (mockMode) { saveBlob(mockExport(format, filters), `reviews.${format}`); return }
  let response: Response
  try { response = await fetch(`/api/export/reviews${queryString({ format, ...filters })}`) }
  catch { throw new ApiError(0, '无法连接导出服务') }
  if (!response.ok) throw new ApiError(response.status, detailMessage(await response.json().catch(() => null), '导出失败'))
  saveBlob(await response.blob(), `reviews.${format}`)
}

export async function exportReviewPackage({ page: _page, page_size: _pageSize, ...filters }: T.SearchFilters) {
  if (mockMode) {
    saveBlob(await mockExportPackage(filters), '复盘教学包.zip')
    return
  }
  const anchor = document.createElement('a')
  anchor.href = `/api/export/package${queryString(filters)}`
  anchor.download = '复盘教学包.zip'
  anchor.click()
}
