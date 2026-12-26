import { modelSlots } from '../types/api'
import type * as T from '../types/api'
import { ApiError } from './client'
import { mockZip } from './mockZip'
import { resetMockAgentEval, routeAgentEval } from './mockAgentEval'

const now = () => new Date().toISOString()
let sequence = 100
const id = (prefix: string) => `${prefix}-${++sequence}`
const fouls = ['拉人', '阻挡', '非法掩护', '推人', '用手推挡', '非法用手', '对手的非法接触', '勾人', '侵犯圆柱体', '挥肘', '击头', '双方犯规', '技术犯规', '破坏性犯规', '恶意犯规', '取消比赛资格犯规', '骗取犯规', '延误比赛']
const violations = ['带球走', '二次运球', '携带球', '三秒', '五秒', '八秒', '进攻时间违例', '球回后场', '脚踢球', '干涉得分', '干扰得分']
export const builtinTags: T.Tag[] = [fouls, violations].flatMap((names, group) => names.map((name, index) => ({
  id: `tag-${group}-${index + 1}`, group_name: group === 0 ? '犯规' : '违例', name, sort_order: index + 1, is_builtin: true,
})))
const factoryDefaults: T.PipelineDefaults = {
  auto_process_on_upload: false, auto_clip_on_upload: false, whistle_detector: 'auto',
  possession_detector: 'auto', reporting_end_detector: 'auto', pre_roll_sec: 12, post_roll_sec: 8,
  targeted_window_radius_sec: 90, vlm_base_url: '', vlm_model: '',
}
const mockWeights = { ...Object.fromEntries(modelSlots.map(slot => [slot, false])), 'referee_pose.onnx': false }
function resolveDefaults(defaults: Pick<T.PipelineDefaults, 'whistle_detector' | 'possession_detector'>) {
  return {
    whistle_detector: defaults.whistle_detector === 'auto' ? 'baseline_narrowband' : defaults.whistle_detector,
    possession_detector: defaults.possession_detector === 'auto' ? 'video_motion_start' : defaults.possession_detector,
    weights: mockWeights,
  }
}
function mockEvidence(start: number, end: number) {
  const split = (start + end) / 2
  return { mode: 'synthetic_mock', attacking_team: 'team_a', boundary_reason: 'mock_team_control',
    team_timeline: [{ start_sec: start, end_sec: split, state: 'team_a' },
      { start_sec: split, end_sec: end, state: 'contested' }] }
}
function mockMatchPrefix(match: Pick<T.MatchSummary, 'match_date' | 'event_name' | 'home_team' | 'away_team'>) {
  const parts = [match.match_date, match.event_name.trim(), `${match.home_team}VS${match.away_team}`].filter(Boolean)
  return parts.join('_')
}
function allocateMockFolder(match: Pick<T.MatchSummary, 'match_date' | 'event_name' | 'home_team' | 'away_team'>, existing: T.MatchSummary[]) {
  const prefix = mockMatchPrefix(match)
  const used = new Set(existing.map(item => item.storage_folder).filter(Boolean))
  let seq = 1
  while (used.has(`${prefix}_${String(seq).padStart(2, '0')}`)) seq++
  return `${prefix}_${String(seq).padStart(2, '0')}`
}
function mockClipFilename(match: Pick<T.MatchSummary, 'match_date' | 'event_name' | 'home_team' | 'away_team'>, seq: number) {
  return `${mockMatchPrefix(match)}_片段${String(seq).padStart(3, '0')}.mp4`
}
function seed() {
  const referees: T.Referee[] = ['张明', '李晨', '王启'].map((name, index) => ({ id: `ref-${index + 1}`, name, level: index ? '一级' : '国家级', notes: '', match_count: 0, created_at: now() }))
  const matches: T.MatchSummary[] = [
    ['match-1', '5v5', '2026-11-28', '城市篮球联赛', '海川队', '北辰队', '86:79'],
    ['match-2', '3v3', '2026-11-26', '青年三人篮球赛', '青松队', '飞扬队', '21:18'],
    ['match-3', '5v5', '2026-11-23', '城市篮球联赛', '北辰队', '南山队', '72:75'],
  ].map(([matchId, format, date, event, home, away, score], index) => {
    const folder = `${mockMatchPrefix({ match_date: date, event_name: event, home_team: home, away_team: away })}_01`
    return {
      id: matchId, match_format: format as T.MatchFormat, match_date: date, match_time: '19:30', event_name: event,
      group_name: index === 1 ? '青年组' : '男子公开组', game_number: `G${12 - index}`, home_team: home, away_team: away,
      score, winner: index === 2 ? away : home, foul_counts: '18:21', tdu_notes: '', special_incidents: '', notes: 'Mock 示例比赛，非真实比赛记录。',
      officials: Object.fromEntries(referees.slice(0, format === '3v3' ? 2 : 3).map((ref, i) => [['CC', 'U1', 'U2'][i], { referee_id: ref.id, name: ref.name }])),
      storage_folder: folder, storage_path: `Mock / 比赛数据/${folder}`,
      media_count: 1, clip_count: 0, reviewed_clip_count: 0, created_at: now(), updated_at: now(),
    }
  })
  const media: T.MediaFileOut[] = matches.map((match, index) => ({
    id: `media-${index + 1}`, match_id: match.id, media_type: 'video', original_name: `${match.home_team}_${match.away_team}_全景.mp4`,
    display_name: '主机位 · 合成演示视频', file_size: 524288, sha256: 'mock-synthetic', duration_sec: 180, fps: 12, width: 960, height: 540,
    has_audio: true, has_waveform: true, camera_label: '主机位', period_label: 'Q1', notes: '合成测试画面及音频；波形为模拟数据。',
    imported_at: now(), stream_url: '/mock-court.mp4', download_url: '/mock-court.mp4', waveform_url: `/api/media/media-${index + 1}/waveform`,
  }))
  const runs: T.AnalysisRunOut[] = media.map((item, index) => ({ id: `run-${index + 1}`, media_id: item.id, run_type: 'full', detector_name: 'baseline_narrowband + fallback_window', detector_version: '0.1.0', status: 'completed', progress: 1, error_message: '', created_at: now(), started_at: now(), finished_at: now() }))
  const events: T.WhistleEventOut[] = media.flatMap((item, i) => [24, 58, 92, 126, 158].map((time, n) => ({
    id: `event-${i}-${n}`, run_id: `run-${i + 1}`, media_id: item.id, source: 'auto', whistle_time_sec: time,
    confidence: [0.96, 0.89, 0.93, 0.74, 0.91][n], suggested_start_sec: time - 12, start_source: 'fallback',
    suggested_end_sec: time + 3, end_offset_sec: 3, end_source: 'fallback', status: n < 2 ? 'clipped' : 'pending', evidence: n === 0 ? mockEvidence(time - 12, time) : { mode: 'synthetic_mock' },
    clip_id: n < 2 ? `clip-${i}-${n}` : null, created_at: now(),
  })))
  const clipSeq = new Map<string, number>()
  const clips: T.ClipOut[] = events.filter(e => e.clip_id).map((event, i) => {
    const match = matches.find(m => m.id === media.find(item => item.id === event.media_id)!.match_id)!
    const seq = (clipSeq.get(match.id) ?? 0) + 1
    clipSeq.set(match.id, seq)
    return { id: event.clip_id!, match_id: match.id,
      media_id: event.media_id, whistle_event_id: event.id, title: ['Q1 拉人判罚', 'Q1 带球走判罚'][i % 2],
      start_sec: event.suggested_start_sec, end_sec: event.suggested_end_sec, status: 'ready',
      filename: mockClipFilename(match, seq), created_at: now() }
  })
  const reviews: T.ReviewOut[] = clips.map((clip, index) => {
    const tag = builtinTags[index % 2 === 0 ? 0 : 18]
    return { id: `review-${index}`, clip_id: clip.id, review_status: index === 1 ? 'flagged' : index === 5 ? 'unreviewed' : 'reviewed',
      call_result: index === 1 ? 'discuss' : index === 5 ? '' : 'correct', whistle_referee_id: referees[index % 3].id, whistle_referee_name: referees[index % 3].name,
      summary: index === 1 ? '中枢脚判定需讨论' : index === 5 ? '' : '观察位置合理，判罚准确', notes: index === 1 ? '建议结合另一机位确认球离手与脚步先后。' : '',
      tag_ids: [tag.id], tags: [tag], revision_count: index === 5 ? 0 : 1, updated_at: now() }
  })
  const revisions: Record<string, T.ReviewRevision[]> = Object.fromEntries(reviews.map(review => [review.clip_id, review.revision_count ? [{ version: 1, snapshot: { ...review }, created_at: now() }] : []]))
  const orphans: T.OrphanReport['items'] = [{ relative_path: '2026-11-28_城市篮球联赛_海川队VS北辰队_01/片段/mock-unindexed.mp4', size_bytes: 131072, category: 'clips' }]
  const models: T.ModelStatus[] = modelSlots.map(slot => ({ slot, installed: false, size_bytes: 0, has_meta: false, sha256: null }))
  const keyframes: Record<string, T.ClipKeyframeOut[]> = {}
  return { orphans, models, importedLegacy: new Set<string>(), backupTargets: new Set<string>(), pipelineDefaults: { ...factoryDefaults }, tags: structuredClone(builtinTags), referees, matches, media, runs, events, clips, reviews, revisions, keyframes }
}
let data = seed()
export function resetMockData() {
  runTimers.forEach(clearInterval)
  runTimers.clear(); runListeners.clear()
  data = seed(); sequence = 100
  resetMockAgentEval()
}
export function mockClipURL(clip: T.ClipOut) {
  const media = data.media.find(item => item.id === clip.media_id)
  return `${media?.stream_url ?? '/mock-court.mp4'}#t=${clip.start_sec},${clip.end_sec}`
}
const fail = (status: number, message: string): never => { throw new ApiError(status, message) }
function required<T>(value: T | undefined): T { return value ?? fail(404, '记录不存在') }
function refreshCounts() {
  data.matches.forEach(match => {
    const clips = data.clips.filter(clip => clip.match_id === match.id)
    match.media_count = data.media.filter(media => media.match_id === match.id).length
    match.clip_count = clips.length
    match.reviewed_clip_count = clips.filter(clip => data.reviews.some(review => review.clip_id === clip.id && review.review_status === 'reviewed')).length
  })
  data.referees.forEach(ref => { ref.match_count = data.matches.filter(match => Object.values(match.officials).some(official => official?.referee_id === ref.id)).length })
}
function emptyReview(clipId: string): T.ReviewOut {
  return { id: id('review'), clip_id: clipId, review_status: 'unreviewed', call_result: '', whistle_referee_id: null, whistle_referee_name: null, summary: '', notes: '', tag_ids: [], tags: [], revision_count: 0, updated_at: now() }
}
function makeClip(body: T.ClipInput) {
  const media = required(data.media.find(item => item.id === body.media_id && item.match_id === body.match_id))
  const match = required(data.matches.find(item => item.id === body.match_id))
  if (!(body.start_sec >= 0 && body.end_sec > body.start_sec && body.end_sec <= (media.duration_sec ?? Infinity))) fail(400, '片段起止时间无效')
  const event = body.whistle_event_id ? required(data.events.find(event => event.id === body.whistle_event_id && event.media_id === media.id)) : null
  const seq = data.clips.filter(item => item.match_id === body.match_id).length + 1
  const clip: T.ClipOut = { ...body, id: id('clip'), status: 'ready', filename: mockClipFilename(match, seq), created_at: now() }
  data.clips.push(clip); data.reviews.push(emptyReview(clip.id))
  if (event) { event.clip_id = clip.id; event.status = 'clipped' }
  return clip
}
function search(params: URLSearchParams): T.SearchResult {
  const items = data.clips.flatMap(clip => {
    const match = required(data.matches.find(m => m.id === clip.match_id))
    const review = data.reviews.find(r => r.clip_id === clip.id) ?? emptyReview(clip.id)
    const event = data.events.find(e => e.id === clip.whistle_event_id)
    const checks: [string, string | null | undefined][] = [['match_id', match.id], ['referee_id', review.whistle_referee_id], ['review_status', review.review_status], ['call_result', review.call_result], ['start_source', event?.start_source ?? 'manual']]
    if (checks.some(([key, value]) => params.get(key) && params.get(key) !== value)) return []
    if (params.get('tag_id') && !review.tag_ids.includes(params.get('tag_id')!)) return []
    if (params.get('group_name') && !review.tags.some(tag => tag.group_name === params.get('group_name'))) return []
    const haystack = [clip.title, match.event_name, match.home_team, match.away_team, review.summary, review.notes, ...review.tags.map(t => t.name)].join(' ').toLowerCase()
    if (params.get('q') && !haystack.includes(params.get('q')!.toLowerCase())) return []
    return [{ clip, match_brief: { id: match.id, match_date: match.match_date, event_name: match.event_name, home_team: match.home_team, away_team: match.away_team }, whistle_event_brief: event ? { whistle_time_sec: event.whistle_time_sec, start_source: event.start_source } : null, review }]
  })
  const page = Math.max(1, Number(params.get('page') || 1)), page_size = Math.max(1, Number(params.get('page_size') || 20))
  return { items: items.slice((page - 1) * page_size, page * page_size), total: items.length, page, page_size }
}

function stats(params: URLSearchParams, refereeId?: string): T.StatsOverviewOut | T.RefereeStatsOut {
  const from = params.get('date_from'), to = params.get('date_to')
  const format = refereeId ? null : params.get('match_format')
  for (const date of [from, to]) {
    if (date && (!/^\d{4}-\d{2}-\d{2}$/.test(date) || new Date(date).toJSON()?.slice(0, 10) !== date))
      fail(422, '日期格式无效')
  }
  if (from && to && from > to) fail(422, '开始日期不能晚于结束日期')
  if (format && format !== '5v5' && format !== '3v3') fail(422, '赛制无效')

  const matches = data.matches.filter(match => (!from || match.match_date >= from)
    && (!to || match.match_date <= to) && (!format || match.match_format === format))
  const matchIds = new Set(matches.map(match => match.id))
  const reviews = new Map(data.reviews.map(review => [review.clip_id, review]))
  const sources = new Map(data.events.map(event => [event.id, event.start_source]))
  const calls: T.CallBreakdown = { correct: 0, missed: 0, incorrect: 0, discuss: 0, unset: 0 }
  const starts: T.StatsOverviewOut['start_source_breakdown'] = { ai_possession: 0, fallback: 0, manual: 0 }
  const tagCounts = new Map<string, number>(), clipsByMatch = new Map<string, number>()
  let total = 0, reviewed = 0, flagged = 0
  for (const clip of data.clips) {
    if (!matchIds.has(clip.match_id)) continue
    clipsByMatch.set(clip.match_id, (clipsByMatch.get(clip.match_id) ?? 0) + 1)
    const review = reviews.get(clip.id)
    if (refereeId && review?.whistle_referee_id !== refereeId) continue
    total++
    calls[review?.call_result || 'unset']++
    starts[sources.get(clip.whistle_event_id ?? '') ?? 'manual']++
    if (review?.review_status === 'reviewed') reviewed++
    if (review?.review_status === 'flagged') flagged++
    for (const tagId of new Set(review?.tag_ids)) tagCounts.set(tagId, (tagCounts.get(tagId) ?? 0) + 1)
  }
  const compare = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0
  const topTags = data.tags.flatMap(tag => {
    const count = tagCounts.get(tag.id)
    return count && ['犯规', '违例'].includes(tag.group_name)
      ? [{ tag_id: tag.id, group_name: tag.group_name, name: tag.name, count }] : []
  }).sort((a, b) => b.count - a.count || compare(a.group_name, b.group_name)
    || compare(a.name, b.name) || compare(a.tag_id, b.tag_id)).slice(0, 10)

  if (refereeId) {
    const referee = data.referees.find(ref => ref.id === refereeId) ?? fail(404, '裁判员不存在')
    const roles = { CC: 0, U1: 0, U2: 0 }
    const recent = matches.sort((a, b) => compare(b.match_date, a.match_date)
      || compare(b.match_time, a.match_time) || compare(b.created_at, a.created_at) || compare(a.id, b.id))
      .flatMap(match => (['CC', 'U1', 'U2'] as const).flatMap(role => {
        if (match.officials[role]?.referee_id !== refereeId) return []
        roles[role]++
        return [{ match_id: match.id, match_date: match.match_date, event_name: match.event_name,
          home_team: match.home_team, away_team: match.away_team, role, clip_count: clipsByMatch.get(match.id) ?? 0 }]
      }))
    return { referee, match_count: new Set(recent.map(match => match.match_id)).size, role_breakdown: roles,
      whistle_clip_count: total, reviewed_whistle_clip_count: reviewed, call_result_breakdown: calls,
      top_tags: topTags, recent_matches: recent.slice(0, 10) }
  }

  const formats = { '5v5': 0, '3v3': 0 }, monthly = new Map<string, T.MonthlyActivity>()
  for (const match of matches) {
    formats[match.match_format]++
    const month = match.match_date.slice(0, 7)
    const activity = monthly.get(month) ?? { month, match_count: 0, clip_count: 0 }
    activity.match_count++
    activity.clip_count += clipsByMatch.get(match.id) ?? 0
    monthly.set(month, activity)
  }
  return { match_count: matches.length, format_breakdown: formats, clip_count: total,
    reviewed_clip_count: reviewed, flagged_clip_count: flagged, review_completion_rate: total ? Number((reviewed / total).toFixed(4)) : 0,
    call_result_breakdown: calls, start_source_breakdown: starts, top_tags: topTags,
    monthly_activity: [...monthly.values()].sort((a, b) => compare(a.month, b.month)) }
}

export async function mockRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const result = await route(path, init)
  refreshCounts()
  return structuredClone(result) as T
}
function route(path: string, init: RequestInit): unknown {
  refreshCounts()
  const url = new URL(path, 'http://mock.local'), parts = url.pathname.split('/').filter(Boolean), method = init.method ?? 'GET'
  const [resource, key, sub, extra] = parts
  const body = typeof init.body === 'string' ? JSON.parse(init.body) : {}
  const agentEvalRes = routeAgentEval(parts, method, url.searchParams, body, data.clips)
  if (agentEvalRes.handled) return agentEvalRes.result
  if (resource === 'reviews' && key === 'batch' && method === 'POST') {
    const input = body as T.BatchReviewInput
    const clipIds = [...new Set(input.clip_ids)]
    const tags = [...input.add_tag_ids, ...input.remove_tag_ids]
    if (!clipIds.length || clipIds.some(id => !data.clips.some(clip => clip.id === id)) || tags.some(id => !data.tags.some(tag => tag.id === id))) fail(422, '片段或标签不存在')
    for (const clipId of clipIds) {
      const review = data.reviews.find(item => item.clip_id === clipId) ?? emptyReview(clipId)
      if (!data.reviews.includes(review)) data.reviews.push(review)
      if (input.review_status != null) review.review_status = input.review_status
      if (input.call_result != null) review.call_result = input.call_result
      review.tag_ids = [...new Set([...review.tag_ids, ...input.add_tag_ids])].filter(id => !input.remove_tag_ids.includes(id))
      review.tags = data.tags.filter(tag => review.tag_ids.includes(tag.id))
      review.updated_at = now()
      review.revision_count++
      ;(data.revisions[clipId] ??= []).push({ version: review.revision_count, snapshot: { ...structuredClone(review) }, created_at: now() })
    }
    return { updated_count: clipIds.length, clip_ids: clipIds }
  }
  if (resource === 'clips' && key === 'batch-delete' && method === 'POST') {
    const ids = [...new Set<string>(body.clip_ids)]
    const deleted_ids = ids.filter(id => data.clips.some(clip => clip.id === id))
    deleted_ids.forEach(removeClip)
    return { deleted_count: deleted_ids.length, deleted_ids, missing_ids: ids.filter(id => !deleted_ids.includes(id)) }
  }
  if (resource === 'system' && key === 'storage-summary') return mockStorage()
  if (resource === 'system' && key === 'backup-full') {
    if (!body.target_dir?.trim() || data.backupTargets.has(body.target_dir)) fail(422, '请输入未使用的备份目录')
    data.backupTargets.add(body.target_dir)
    const storage = mockStorage()
    return { target_dir: body.target_dir, db_sha256: 'a'.repeat(64), integrity: 'ok', files_copied: body.include_files ? data.media.length + data.clips.length + data.orphans.length : 0, total_bytes: storage.db_size_bytes + (body.include_files ? storage.total_files_bytes : 0) }
  }
  if (resource === 'system' && key === 'orphans') {
    if (method === 'GET') return { items: data.orphans, total_bytes: data.orphans.reduce((sum, item) => sum + item.size_bytes, 0) }
    if (sub === 'clean' && method === 'POST') {
      if (body.confirm !== true || !Array.isArray(body.relative_paths)) fail(422, '需要确认清理范围')
      const removed = data.orphans.filter(item => body.relative_paths.includes(item.relative_path))
      data.orphans = data.orphans.filter(item => !removed.includes(item))
      return { deleted_count: removed.length, freed_bytes: removed.reduce((sum, item) => sum + item.size_bytes, 0) }
    }
  }
  if (resource === 'system' && key === 'models') {
    if (method === 'GET') return { items: data.models }
    if (sub === 'upload' && init.body instanceof FormData) {
      const form = init.body
      const model = data.models.find(item => item.slot === form.get('slot'))
      const file = form.get('model_file'), meta = form.get('meta_file')
      if (!model || !(file instanceof File) || !file.size || !/\.onnx$/i.test(file.name)) return fail(422, '请选择非空 ONNX 模型')
      return mockInstallModel(model, file, meta instanceof File ? meta : undefined)
    }
  }
  if (resource === 'system' && key === 'legacy-import' && method === 'POST') {
    if (!body.legacy_dir?.trim() || typeof body.dry_run !== 'boolean') fail(422, '旧库目录与预演标志必填')
    const skipped = data.importedLegacy.has(body.legacy_dir)
    if (!body.dry_run && !skipped) {
      const example = data.matches[0] ?? seed().matches[0]
      const matchId = id('legacy-match')
      const referee: T.Referee = { id: id('legacy-ref'), name: `模拟旧库裁判 ${sequence}`, level: '', notes: '', match_count: 1, created_at: now() }
      data.referees.push(referee)
      data.matches.push({ ...example, id: matchId, event_name: '模拟旧库导入比赛', officials: { CC: { referee_id: referee.id, name: referee.name } } })
      data.media.push({ ...seed().media[0], id: id('legacy-media'), match_id: matchId })
      data.importedLegacy.add(body.legacy_dir)
    }
    return { dry_run: body.dry_run, matches: skipped ? 0 : 1, referees: skipped ? 0 : 1, media: skipped ? 0 : 1, skipped: skipped ? 3 : 0 }
  }
  if (resource === 'system' && key === 'whistle-dataset' && sub === 'preview' && method === 'GET') {
    const items = data.media.filter(m => m.has_audio).map(m => {
      const evs = data.events.filter(e => e.media_id === m.id)
      const positive_count = evs.filter(e => e.status === 'confirmed' || e.status === 'clipped' || (e.source === 'manual' && e.status !== 'dismissed')).length
      const hard_negative_count = evs.filter(e => e.status === 'dismissed').length
      const match = data.matches.find(item => item.id === m.match_id)
      return {
        match_id: m.match_id,
        match_label: match ? `${match.match_date} ${match.home_team} VS ${match.away_team}` : m.match_id,
        media_id: m.id, display_name: m.display_name, duration_sec: m.duration_sec,
        positive_count, hard_negative_count,
      }
    }).filter(item => item.positive_count > 0)
    return {
      eligible_match_count: new Set(items.map(i => i.match_id)).size,
      eligible_media_count: items.length,
      total_positive_whistles: items.reduce((sum, i) => sum + i.positive_count, 0),
      total_hard_negatives: items.reduce((sum, i) => sum + i.hard_negative_count, 0),
      skipped_missing_media_count: 0,
      items,
    }
  }
  if (resource === 'system' && key === 'pipeline-defaults') {
    if (method === 'PUT') data.pipelineDefaults = { ...factoryDefaults, ...body }
    return { ...data.pipelineDefaults, resolved: {
      ...resolveDefaults(data.pipelineDefaults),
      reporting_end_detector: data.pipelineDefaults.reporting_end_detector === 'auto' ? 'video_reporting_end' : data.pipelineDefaults.reporting_end_detector,
      weights: { ...mockWeights, ...Object.fromEntries(data.models.map(model => [model.slot, model.installed])) },
      vlm_configured: mockVlmConfigured(),
    } }
  }
  if (resource === 'health') return { status: 'ok', db_ready: true, version: '0.1.0-mock' }
  if (resource === 'stats' && method === 'GET') {
    if (key === 'overview') return stats(url.searchParams)
    if (key === 'referees' && sub) return stats(url.searchParams, decodeURIComponent(sub))
  }
  if (resource === 'system') return fail(400, 'Mock 模式仅保存在当前浏览器内存；请切换真实 API 后执行数据库备份。')
  if (resource === 'tags') {
    if (method === 'GET') return { groups: [...new Set(data.tags.map(t => t.group_name))].map(group_name => ({ group_name, tags: data.tags.filter(t => t.group_name === group_name) })) }
    if (method === 'DELETE') {
      const tag = required(data.tags.find(t => t.id === key)); if (tag.is_builtin) fail(400, '内置标签不可删除')
      data.tags = data.tags.filter(t => t.id !== key)
      data.reviews.forEach(review => { review.tag_ids = review.tag_ids.filter(id => id !== key); review.tags = review.tags.filter(t => t.id !== key) })
      return
    }
    if (!body.name?.trim()) fail(400, '请输入标签名称')
    if (data.tags.some(t => t.group_name === body.group_name && t.name === body.name.trim())) fail(409, '标签已存在')
    const tag = { ...body, name: body.name.trim(), id: id('tag'), sort_order: data.tags.length + 1, is_builtin: false }; data.tags.push(tag); return tag
  }
  if (resource === 'referees') {
    if (method === 'GET') return { items: data.referees.filter(r => !url.searchParams.get('q') || r.name.includes(url.searchParams.get('q')!)) }
    if (method === 'DELETE') {
      const ref = required(data.referees.find(r => r.id === key)); if (ref.match_count) fail(409, '该裁判员已关联比赛，无法删除')
      data.referees = data.referees.filter(r => r.id !== key); return
    }
    if (!body.name?.trim()) fail(400, '请输入裁判员姓名')
    if (data.referees.some(r => r.name === body.name.trim() && r.id !== key)) fail(409, '裁判员姓名已存在')
    const ref = method === 'PATCH' ? required(data.referees.find(r => r.id === key)) : { id: id('ref'), created_at: now(), match_count: 0 }
    Object.assign(ref, body, { name: body.name.trim() }); if (method === 'POST') data.referees.push(ref as T.Referee)
    data.matches.forEach(match => Object.values(match.officials).forEach(official => { if (official?.referee_id === ref.id) official.name = body.name.trim() }))
    return ref
  }
  if (resource === 'matches') {
    if (sub === 'media') {
      if (extra === 'link' && method === 'POST') {
        const cleaned = String(body.source_path ?? '').trim().replace(/^["']|["']$/g, '')
        if (!cleaned) fail(422, '请输入有效的本机视频或音频路径')
        const name = cleaned.split(/[\\/]/).pop() || cleaned
        const ext = name.split('.').pop()?.toLowerCase() ?? ''
        const allowed = ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg']
        if (!allowed.includes(ext)) fail(422, '不支持的文件格式，请选择视频或音频文件')
        const existing = data.media.find(m => m.match_id === key && m.external_path === cleaned)
        if (existing) return { duplicate: true, media: existing }
        const mediaType: T.MediaType = body.media_type || (['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg'].includes(ext) ? 'audio' : 'video')
        const item: T.MediaFileOut = {
          id: id('media'), match_id: key, media_type: mediaType, original_name: name, display_name: name,
          file_size: 4_294_967_296, sha256: `fast:${id('hash')}`, duration_sec: 180, fps: 12, width: 1920, height: 1080,
          has_audio: true, has_waveform: true, camera_label: body.camera_label || '本机直连', period_label: body.period_label || '',
          notes: body.notes || '', imported_at: now(), stream_url: '/mock-court.mp4', download_url: '/mock-court.mp4',
          waveform_url: null, source_mode: 'linked', external_path: cleaned,
        }
        item.waveform_url = `/api/media/${item.id}/waveform`
        data.media.push(item)
        return { duplicate: false, media: item }
      }
      return { items: data.media.filter(m => m.match_id === key) }
    }
    if (sub === 'clips') return { items: data.clips.filter(c => c.match_id === key).map(c => ({ ...c, review: data.reviews.find(r => r.clip_id === c.id) })) }
    if (method === 'GET') {
      if (key) return required(data.matches.find(m => m.id === key))
      const p = url.searchParams
      const items = data.matches.filter(m => (!p.get('match_format') || m.match_format === p.get('match_format')) && (!p.get('match_date') || m.match_date === p.get('match_date')) && (!p.get('referee_id') || Object.values(m.officials).some(o => o?.referee_id === p.get('referee_id'))) && (!p.get('q') || [m.event_name, m.home_team, m.away_team, m.game_number].join(' ').includes(p.get('q')!)))
      return { items, total: items.length }
    }
    if (method === 'DELETE') {
      required(data.matches.find(m => m.id === key))
      const mediaIds = data.media.filter(m => m.match_id === key).map(m => m.id)
      data.clips.filter(c => c.match_id === key).forEach(c => removeClip(c.id))
      data.matches = data.matches.filter(m => m.id !== key); data.media = data.media.filter(m => m.match_id !== key)
      data.runs = data.runs.filter(r => !mediaIds.includes(r.media_id)); data.events = data.events.filter(e => !mediaIds.includes(e.media_id)); return
    }
    if (body.match_format === '3v3' && body.officials?.U2) fail(400, '3v3 不允许 U2 裁判')
    const officials = Object.fromEntries(Object.entries(body.officials ?? {}).filter(([, name]) => typeof name === 'string' && name.trim()).map(([role, name]) => {
      let ref = data.referees.find(r => r.name === String(name).trim())
      if (!ref) { ref = { id: id('ref'), name: String(name).trim(), level: '', notes: '', match_count: 0, created_at: now() }; data.referees.push(ref) }
      return [role, { referee_id: ref.id, name: ref.name }]
    }))
    if (method === 'PATCH') { const match = required(data.matches.find(m => m.id === key)); Object.assign(match, body, { officials, updated_at: now() }); return match }
    const storage_folder = allocateMockFolder(body, data.matches)
    const match = { ...body, id: id('match'), officials, storage_folder, storage_path: `Mock / 比赛数据/${storage_folder}`, media_count: 0, clip_count: 0, reviewed_clip_count: 0, created_at: now(), updated_at: now() }; data.matches.unshift(match); return match
  }
  if (resource === 'detectors') return {
    whistle: [{ name: 'baseline_narrowband', version: '0.1.0', kind: 'whistle', description: '窄带哨声基线', default_params: {} }],
    reporting_end: [{ name: 'video_reporting_end', version: '0.1.0', kind: 'reporting_end', description: '记录台运动定界', default_params: {} }],
    possession: [{ name: 'video_motion_start', version: '0.1.0', kind: 'possession', description: '视觉运动切分', default_params: {} },
      { name: 'fallback_window', version: '0.1.0', kind: 'possession', description: '固定前滚窗口（兜底，非 AI 识别）', default_params: { pre_roll_sec: 12 } }],
  }
  if (resource === 'media') {
    if (key === 'pick-local-file' && method === 'POST') {
      return { cancelled: false, path: 'D:\\比赛录像\\模拟弹窗选中_WCBA全场.mp4' }
    }
    const media = required(data.media.find(m => m.id === key))
    if (sub === 'targeted-whistle-search' && method === 'POST') return targetedMockSearch(media, body)
    if (sub === 'refine-boundaries' && method === 'POST') return refineMockBoundaries(media, body)
    if (sub === 'waveform') return { media_id: key, duration_sec: media.duration_sec ?? 180, sample_interval_sec: 0.1,
      peaks: Array.from({ length: Math.ceil((media.duration_sec ?? 180) * 10) }, (_, i) => [24, 58, 92, 126, 158].some(t => Math.abs(i / 10 - t) < 0.35) ? 0.95 : 0.06 + Math.abs(Math.sin(i * 1.79) * Math.cos(i * 0.13)) * 0.28) }
    if (sub === 'analysis-runs') {
      if (method === 'GET') return { items: data.runs.filter(r => r.media_id === key) }
      return startMockRun(media, body)
    }
    if (sub === 'whistle-events') {
      if (method === 'GET') return { items: data.events.filter(e => e.media_id === key && (!url.searchParams.get('run_id') || e.run_id === url.searchParams.get('run_id')) && (!url.searchParams.get('status') || e.status === url.searchParams.get('status'))) }
      if (!(body.suggested_start_sec >= 0 && body.suggested_start_sec <= body.whistle_time_sec && body.whistle_time_sec <= body.suggested_end_sec && body.suggested_end_sec <= (media.duration_sec ?? Infinity))) fail(400, '人工标哨时间无效')
      const event: T.WhistleEventOut = { ...body, id: id('event'), media_id: key, run_id: null, source: 'manual', start_source: 'manual', end_source: 'manual', confidence: null, status: 'pending', evidence: {}, clip_id: null, created_at: now() }; data.events.push(event); return event
    }
    if (method === 'PATCH') { Object.assign(media, body); return media }
    if (method === 'DELETE') {
      data.clips.filter(c => c.media_id === key).forEach(c => removeClip(c.id)); data.events = data.events.filter(e => e.media_id !== key)
      data.runs = data.runs.filter(r => r.media_id !== key); data.media = data.media.filter(m => m.id !== key); return
    }
  }
  if (resource === 'analysis-runs') return required(data.runs.find(r => r.id === key))
  if (resource === 'whistle-events') {
    if (key === 'batch-dismiss' && method === 'POST') {
      const ids: string[] = Array.isArray(body.event_ids) ? [...new Set(body.event_ids as string[])] : []
      const dismissedIds: string[] = []
      const missingIds: string[] = []
      let deletedClips = 0
      for (const eid of ids) {
        const ev = data.events.find(e => e.id === eid)
        if (!ev) { missingIds.push(eid); continue }
        const linkedClips = data.clips.filter(c => c.whistle_event_id === ev.id)
        linkedClips.forEach(c => { removeClip(c.id); deletedClips++ })
        ev.clip_id = null
        ev.status = 'dismissed'
        dismissedIds.push(ev.id)
      }
      return { dismissed_count: dismissedIds.length, deleted_clips_count: deletedClips, event_ids: dismissedIds, missing_ids: missingIds }
    }
    const event = required(data.events.find(e => e.id === key))
    const start = body.suggested_start_sec ?? event.suggested_start_sec, end = body.suggested_end_sec ?? event.suggested_end_sec
    const media = required(data.media.find(m => m.id === event.media_id))
    if (!(start >= 0 && end > start && end <= (media.duration_sec ?? Infinity))) fail(400, '起止时间无效')
    if (body.status === 'dismissed') {
      data.clips.filter(c => c.whistle_event_id === event.id).forEach(c => removeClip(c.id))
      event.clip_id = null
    }
    if (start !== event.suggested_start_sec) {
      event.start_source = 'manual'
      delete event.evidence.possession_reason
    }
    if (end !== event.suggested_end_sec) {
      event.end_source = 'manual'
      delete event.evidence.reporting_end_reason
    }
    Object.assign(event, body); return event
  }
  if (resource === 'clips') {
    if (key === 'batch') {
      let count = 0
      for (const eventId of body.event_ids) {
        const event = required(data.events.find(e => e.id === eventId && e.media_id === body.media_id))
        if (event.clip_id && body.skip_existing) continue
        if (event.status === 'dismissed') continue
        const media = required(data.media.find(m => m.id === body.media_id))
        makeClip({ match_id: media.match_id, media_id: media.id, whistle_event_id: event.id, title: `哨声 ${event.whistle_time_sec.toFixed(1)}s`, start_sec: event.suggested_start_sec, end_sec: event.suggested_end_sec }); count++
      }
      return { job_id: id('job'), queued_count: count }
    }
    if (key === 'merge' && method === 'POST') {
      const ids: string[] = Array.isArray(body.event_ids) ? [...new Set(body.event_ids as string[])] : []
      if (ids.length < 2) fail(422, '请至少选择 2 声哨声进行合并')
      const media = required(data.media.find(m => m.id === body.media_id))
      const selectedEvents = ids.map(eid => required(data.events.find(e => e.id === eid && e.media_id === media.id))).sort((a, b) => a.whistle_time_sec - b.whistle_time_sec)
      for (const ev of selectedEvents) {
        data.clips.filter(c => c.whistle_event_id === ev.id).forEach(c => removeClip(c.id))
        ev.clip_id = null
      }
      const start_sec = Math.min(...selectedEvents.map(e => e.suggested_start_sec))
      const end_sec = Math.max(...selectedEvents.map(e => e.suggested_end_sec))
      const primary = selectedEvents[0]
      const clip = makeClip({
        match_id: media.match_id, media_id: media.id, whistle_event_id: primary.id,
        title: (typeof body.title === 'string' && body.title.trim()) || `合并哨声 ${primary.whistle_time_sec.toFixed(1)}s`,
        start_sec, end_sec,
      })
      for (const secondary of selectedEvents.slice(1)) {
        secondary.status = 'confirmed'
        secondary.evidence = { ...secondary.evidence, merged_into_clip_id: clip.id }
      }
      return clip
    }
    if (!key && method === 'POST') return makeClip(body)
    const clip = required(data.clips.find(c => c.id === key))
    if (sub === 'recut' && method === 'PATCH') {
      const media = required(data.media.find(item => item.id === clip.media_id))
      const { start_sec, end_sec, title } = body
      if (!Number.isFinite(start_sec) || !Number.isFinite(end_sec) || !(0 <= start_sec && start_sec < end_sec && end_sec <= (media.duration_sec ?? 0))) {
        fail(422, '起止时间必须满足 0 <= start < end <= 素材时长')
      }
      if (title !== undefined && typeof title !== 'string') fail(422, '片段标题必须为文本')
      Object.assign(clip, { start_sec, end_sec, ...(title !== undefined ? { title } : {}), status: 'ready' })
      const sha256 = (++sequence).toString(16).padStart(64, '0')
      return { ...clip, sha256, stream_url: mockClipURL(clip), thumbnail_url: `/court.svg?v=${sha256}` }
    }
    if (sub === 'keyframes') {
      if (method === 'GET') return { items: data.keyframes[key] ?? [] }
      if (method === 'POST') {
        const form = init?.body
        if (!(form instanceof FormData)) return fail(422, '需要 multipart 表单')
        const image = form.get('image')
        const frameSec = Number(form.get('frame_sec') ?? 0)
        const caption = String(form.get('caption') ?? '').trim()
        if (!image || typeof image === 'string') return fail(422, '缺少标注图片')
        let imageUrl = '/court.svg'
        try {
          if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
            imageUrl = URL.createObjectURL(image)
          }
        } catch {
          imageUrl = '/court.svg'
        }
        const kf: T.ClipKeyframeOut = {
          id: id('kf'), clip_id: key, frame_sec: Number.isFinite(frameSec) ? frameSec : 0,
          caption, image_url: imageUrl, created_at: now(),
        }
        ;(data.keyframes[key] ??= []).push(kf)
        return kf
      }
      if (method === 'DELETE' && extra) {
        const list = data.keyframes[key] ?? []
        if (!list.some(item => item.id === extra)) fail(404, '标注不存在')
        data.keyframes[key] = list.filter(item => item.id !== extra)
        return
      }
    }
    if (sub === 'review') {
      const review = required(data.reviews.find(r => r.clip_id === key))
      if (extra === 'revisions') return { items: data.revisions[key] ?? [] }
      if (method === 'GET') return review
      if (body.tag_ids.some((tagId: string) => !data.tags.some(t => t.id === tagId))) fail(400, '标签不存在')
      Object.assign(review, body, { tags: data.tags.filter(t => body.tag_ids.includes(t.id)), whistle_referee_name: data.referees.find(r => r.id === body.whistle_referee_id)?.name ?? null, revision_count: review.revision_count + 1, updated_at: now() })
      ;(data.revisions[key] ??= []).push({ version: review.revision_count, snapshot: structuredClone(review) as unknown as Record<string, unknown>, created_at: now() }); return review
    }
    if (method === 'DELETE') { removeClip(key); return }
    return { ...clip, review: data.reviews.find(r => r.clip_id === key) }
  }
  if (resource === 'search') return search(url.searchParams)
  return fail(404, `Mock 尚无此端点：${method} ${url.pathname}`)
}
async function mockInstallModel(model: T.ModelStatus, file: File, meta?: File) {
  const sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer())), byte => byte.toString(16).padStart(2, '0')).join('')
  if (meta) {
    let metadata: unknown
    try { metadata = JSON.parse(await meta.text()) } catch { return fail(422, '元数据不是有效 JSON') }
    if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return fail(422, '元数据必须是 JSON 对象')
    if ('sha256' in metadata && metadata.sha256 !== sha256) return fail(422, '模型 SHA-256 与元数据不一致')
  }
  Object.assign(model, { installed: true, size_bytes: file.size, has_meta: Boolean(meta), sha256 })
  return model
}

function mockStorage(): T.StorageSummary {
  const matches = data.matches.map(match => {
    const media_bytes = data.media.filter(item => item.match_id === match.id).reduce((sum, item) => sum + item.file_size, 0)
    const clip_bytes = data.clips.filter(item => item.match_id === match.id).length * 65536
    return { match_id: match.id, match_date: match.match_date, event_name: match.event_name, home_team: match.home_team, away_team: match.away_team, storage_folder: match.storage_folder, media_bytes, clip_bytes, total_bytes: media_bytes + clip_bytes }
  }).sort((a, b) => b.total_bytes - a.total_bytes)
  const orphanBytes = (category: string) => data.orphans.filter(item => item.category === category).reduce((sum, item) => sum + item.size_bytes, 0)
  const categories = {
    matches: matches.reduce((sum, item) => sum + item.media_bytes, orphanBytes('matches')),
    clips: matches.reduce((sum, item) => sum + item.clip_bytes, orphanBytes('clips')),
    exports: 0,
  }
  return { data_dir: 'Mock / data', files_dir: 'Mock / 比赛数据', db_size_bytes: 98304, total_files_bytes: categories.matches + categories.clips, categories, matches }
}
function removeClip(key: string) {
  data.clips = data.clips.filter(c => c.id !== key); data.reviews = data.reviews.filter(r => r.clip_id !== key); delete data.revisions[key]; delete data.keyframes[key]
  data.events.forEach(e => { if (e.clip_id === key) { e.clip_id = null; e.status = 'confirmed' } })
}

const runTimers = new Map<string, ReturnType<typeof setInterval>>()
const runListeners = new Map<string, Set<(value: T.RunProgress) => void>>()
const runProgress = new WeakMap<T.AnalysisRunOut, T.RunProgress>()

function mockVlmConfigured() {
  return Boolean(data.pipelineDefaults.vlm_base_url && data.pipelineDefaults.vlm_model)
}

function targetedMockSearch(media: T.MediaFileOut, input: T.TargetedSearchInput): T.TargetedSearchOut {
  const duration = media.duration_sec ?? 0
  const windows = input.windows
  if (!duration || !Array.isArray(windows) || windows.length < 1 || windows.length > 20 ||
    windows.some(window => !(window.center_sec >= 0 && window.center_sec <= duration && Number.isFinite(window.radius_sec) && window.radius_sec > 0))) {
    return fail(422, '请输入 1–20 个有效记忆窗口')
  }
  const searched_windows: [number, number][] = []
  const spans = windows.map(({ center_sec, radius_sec }): [number, number] =>
    [Math.max(0, center_sec - radius_sec), Math.min(duration, center_sec + radius_sec)]).sort((a, b) => a[0] - b[0])
  for (const span of spans) {
    const last = searched_windows.at(-1)
    if (last && span[0] <= last[1]) last[1] = Math.max(last[1], span[1])
    else searched_windows.push(span)
  }
  const run: T.AnalysisRunOut = {
    id: id('run'), media_id: media.id, run_type: 'whistle', detector_name: resolveDefaults({ ...data.pipelineDefaults, whistle_detector: input.whistle_detector }).whistle_detector,
    detector_version: '0.1.0-mock', status: 'completed', progress: 1, error_message: '', created_at: now(), started_at: now(), finished_at: now(),
  }
  const items: T.WhistleEventOut[] = [24, 58, 92, 126, 158].filter(time => searched_windows.some(([start, end]) => time >= start && time <= end)).map(time => {
    const nearest = windows.filter(window => Math.abs(window.center_sec - time) <= window.radius_sec)
      .sort((a, b) => Math.abs(a.center_sec - time) - Math.abs(b.center_sec - time))[0]
    return {
      id: id('event'), run_id: run.id, media_id: media.id, source: 'auto', whistle_time_sec: time, confidence: 0.91,
      suggested_start_sec: Math.max(0, time - data.pipelineDefaults.pre_roll_sec), start_source: 'fallback',
      suggested_end_sec: Math.min(duration, time + data.pipelineDefaults.post_roll_sec), end_source: 'fallback',
      end_offset_sec: data.pipelineDefaults.post_roll_sec, status: 'pending', evidence: { memory_label: nearest?.label ?? '', mode: 'synthetic_mock' }, clip_id: null, created_at: now(),
    }
  })
  data.runs.push(run)
  data.events.push(...items)
  return { run, searched_windows, items }
}

function refineMockBoundaries(media: T.MediaFileOut, input: T.RefineBoundariesInput): T.AnalysisRunOut {
  const ids = [...new Set(input.event_ids)]
  const targets = ids.map(id => data.events.find(event => event.id === id && event.media_id === media.id))
  const zone = input.table_zone
  if (!ids.length || targets.some(event => !event) || !Number.isFinite(input.pre_roll_sec) || input.pre_roll_sec < 0 ||
    !Number.isFinite(input.post_roll_sec) || input.post_roll_sec < 0 ||
    (zone && (zone.length !== 4 || !zone.every(n => n >= 0 && n <= 1) || zone[0] >= zone[2] || zone[1] >= zone[3]))) {
    return fail(422, '哨声、前后滚时间或记录台区域无效')
  }
  if (input.use_vlm && !mockVlmConfigured()) return fail(422, 'VLM 尚未配置')
  const run: T.AnalysisRunOut = {
    id: id('run'), media_id: media.id, run_type: 'full', detector_name: input.use_vlm ? 'vlm_reporting_end' : input.reporting_end_detector,
    detector_version: '0.1.0-mock', status: 'queued', progress: 0, error_message: '', created_at: now(), started_at: null, finished_at: null,
  }
  data.runs.push(run)
  let processed = 0, clips = 0
  const timer = setInterval(() => {
    if (!data.runs.includes(run)) {
      clearInterval(timer)
      runTimers.delete(run.id)
      return
    }
    run.started_at ??= now()
    try {
      const event = targets[processed]!
      if (!data.events.includes(event)) throw new Error('候选已不存在')
      const time = event.whistle_time_sec
      const visual = media.media_type === 'video'
      const aiStart = visual && (input.use_vlm || input.possession_detector !== 'fallback_window') && time > 0
      const aiEnd = visual && (input.use_vlm || input.reporting_end_detector !== 'fallback_end_window') && time < (media.duration_sec ?? time)
      event.suggested_start_sec = Math.max(0, time - (aiStart ? 6 : input.pre_roll_sec))
      event.suggested_end_sec = Math.min(media.duration_sec ?? Infinity, time + (aiEnd ? 4.5 : input.post_roll_sec))
      event.start_source = aiStart ? 'ai_possession' : 'fallback'
      event.end_source = aiEnd ? input.use_vlm ? 'vlm_reporting' : 'ai_reporting' : 'fallback'
      event.end_offset_sec = event.suggested_end_sec - time
      Object.assign(event.evidence, {
        possession_reason: aiStart ? '模拟判定：球权转换后进攻方开始组织回合。' : '模拟判定：未取得球权证据，使用前滚时间。',
        reporting_end_reason: aiEnd ? `模拟判定：裁判报号后离开${zone ? '所选记录台区域' : '记录台方向'}。` : '模拟判定：未取得报号结束证据，使用后滚时间。',
      })
      if (input.auto_clip && !event.clip_id) {
        makeClip({ match_id: media.match_id, media_id: media.id, whistle_event_id: event.id,
          title: String(event.evidence.memory_label || `哨声 ${time.toFixed(1)}s`), start_sec: event.suggested_start_sec, end_sec: event.suggested_end_sec })
        clips++
      }
      processed++
      run.progress = processed / targets.length
      run.status = processed === targets.length ? 'completed' : 'running'
    } catch (error) {
      run.status = 'failed'
      run.error_message = error instanceof Error ? error.message : '模拟定界失败'
    }
    if (run.status !== 'running') {
      run.finished_at = now()
      clearInterval(timer)
      runTimers.delete(run.id)
    }
    const snapshot: T.RunProgress = { status: run.status, progress: run.progress, events_count: processed, clips_count: clips,
      message: run.status === 'failed' ? run.error_message : run.status === 'completed' ? '模拟双向定界完成' : '正在模拟双向定界' }
    runProgress.set(run, snapshot)
    runListeners.get(run.id)?.forEach(listener => listener(snapshot))
  }, 350)
  runTimers.set(run.id, timer)
  return run
}

function startMockRun(media: T.MediaFileOut, input: T.AnalysisInput) {
  const resolved = resolveDefaults(input)
  const run: T.AnalysisRunOut = { id: id('run'), media_id: media.id, run_type: input.run_type,
    detector_name: resolved.whistle_detector, detector_version: '0.1.0-mock', status: 'queued',
    progress: 0, error_message: '', created_at: now(), started_at: null, finished_at: null }
  data.runs.push(run)
  let step = 0
  let events: T.WhistleEventOut[] = []
  const timer = setInterval(() => {
    if (!data.runs.includes(run)) { clearInterval(timer); runTimers.delete(run.id); return }
    step++
    const terminal = step === 5
    run.status = terminal ? 'completed' : 'running'
    run.progress = step / 5
    run.started_at ??= now()
    if (step === (input.auto_clip ? 4 : 5)) {
      const { pre_roll_sec, post_roll_sec } = input.params
      const duration = media.duration_sec ?? 180
      const previous = data.events.filter(e => e.media_id === media.id && e.run_id === `run-${media.id.split('-')[1]}`)
      const times = previous.length ? previous.map(e => e.whistle_time_sec) : [Math.min(24, duration / 2)]
      events = times.map(time => ({
        id: id('event'), run_id: run.id, media_id: media.id, source: 'auto', whistle_time_sec: time, confidence: 0.91,
        suggested_start_sec: Math.max(0, time - pre_roll_sec), suggested_end_sec: Math.min(duration, time + post_roll_sec),
        end_offset_sec: post_roll_sec, start_source: 'fallback', end_source: 'fallback', status: 'pending',
        evidence: mockEvidence(Math.max(0, time - 12), time), clip_id: null, created_at: now(),
      }))
      data.events.push(...events)
    }
    if (input.auto_clip && step >= 4) {
      const batch = step === 4 ? events.slice(0, Math.ceil(events.length / 2)) : events.filter(event => !event.clip_id)
      for (const event of batch) {
        if (event.suggested_end_sec <= event.suggested_start_sec) continue
        makeClip({ match_id: media.match_id, media_id: media.id, whistle_event_id: event.id,
          title: `自动复盘 ${events.indexOf(event) + 1}`, start_sec: event.suggested_start_sec, end_sec: event.suggested_end_sec })
      }
    }
    const clips = events.filter(event => event.clip_id).length
    const phase = terminal ? 'completed' : step <= 2 ? 'whistle' : step === 3 ? 'possession' : 'clipping'
    const snapshot: T.RunProgress = { status: run.status, progress: run.progress,
      message: terminal ? '模拟检测完成' : phase === 'clipping' ? `clipping ${clips}/${events.length}` : '正在分析模拟信号',
      events_count: events.length, ...(input.auto_clip ? { phase, clips_count: clips } : {}) }
    runProgress.set(run, snapshot)
    if (terminal) {
      run.finished_at = now(); clearInterval(timer); runTimers.delete(run.id)
    }
    runListeners.get(run.id)?.forEach(listener => listener(snapshot))
  }, 350)
  runTimers.set(run.id, timer)
  return run
}

export function mockSubscribe(runId: string, callback: (value: T.RunProgress) => void, onError: (message: string) => void) {
  const run = data.runs.find(r => r.id === runId)
  if (!run) { onError('任务不存在'); return () => {} }
  const listeners = runListeners.get(runId) ?? new Set()
  listeners.add(callback); runListeners.set(runId, listeners)
  queueMicrotask(() => {
    if (listeners.has(callback)) callback(runProgress.get(run) ?? { status: run.status, progress: run.progress,
      message: run.status === 'completed' ? '模拟检测完成' : '等待处理',
      events_count: data.events.filter(event => event.run_id === runId).length })
  })
  return () => { listeners.delete(callback); if (!listeners.size) runListeners.delete(runId) }
}
export async function mockUpload(matchId: string, file: File, type: T.MediaType | '', progress: (value: number) => void, options?: T.AutoUploadOptions): Promise<T.MediaUploadResponse> {
  required(data.matches.find(m => m.id === matchId))
  const sha = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))).map(b => b.toString(16).padStart(2, '0')).join('')
  const duplicate = data.media.find(m => m.match_id === matchId && m.sha256 === sha)
  if (duplicate) { progress(1); return { duplicate: true, media: structuredClone(duplicate) } }
  const mediaType = type || (file.type.startsWith('audio/') ? 'audio' : file.type.startsWith('video/') || /\.(mp4|mov|mkv|avi|webm|m4v)$/i.test(file.name) ? 'video' : 'doc')
  if (mediaType === 'scoresheet') data.media = data.media.filter(m => m.match_id !== matchId || m.media_type !== 'scoresheet')
  const url = URL.createObjectURL(file)
  const playable = mediaType === 'video' || mediaType === 'audio'
  const duration = playable ? await new Promise<number | null>(resolve => {
    const element = document.createElement(mediaType === 'video' ? 'video' : 'audio')
    const timer = setTimeout(() => { element.removeAttribute('src'); element.load(); resolve(null) }, 5000)
    element.onloadedmetadata = () => { clearTimeout(timer); resolve(Number.isFinite(element.duration) ? element.duration : null); element.removeAttribute('src'); element.load() }
    element.onerror = () => { clearTimeout(timer); resolve(null) }; element.src = url
  }) : null
  const media: T.MediaFileOut = { id: id('media'), match_id: matchId, media_type: mediaType, original_name: file.name, display_name: file.name, file_size: file.size, sha256: sha, duration_sec: duration,
    fps: null, width: null, height: null, has_audio: playable, has_waveform: playable && duration !== null, camera_label: '', period_label: '', notes: '', imported_at: now(), stream_url: url, download_url: url, waveform_url: null }
  data.media.push(media)
  const defaults = data.pipelineDefaults
  const run = mediaType === 'video' && options?.auto_process ? startMockRun(media, {
    run_type: 'full', whistle_detector: defaults.whistle_detector, possession_detector: defaults.possession_detector,
    auto_clip: options.auto_clip, params: { pre_roll_sec: defaults.pre_roll_sec, post_roll_sec: defaults.post_roll_sec },
  }) : undefined
  progress(1); refreshCounts()
  return { duplicate: false, media: structuredClone(media), ...(run ? { auto_run_id: run.id } : {}) }
}
export function mockExport(format: 'json' | 'csv', filters: object) {
  const params = new URLSearchParams(Object.entries(filters).filter(([, v]) => v).map(([k, v]) => [k, String(v)]))
  params.set('page_size', String(data.clips.length || 1))
  const rows = search(params).items.map(item => ({ 比赛: `${item.match_brief.home_team} vs ${item.match_brief.away_team}`, 日期: item.match_brief.match_date,
    片段: item.clip.title, 开始秒: item.clip.start_sec, 结束秒: item.clip.end_sec, 标签: item.review?.tags.map(t => t.name).join('、') ?? '',
    复盘状态: item.review?.review_status ?? 'unreviewed', 判罚结论: item.review?.call_result ?? '', 摘要: item.review?.summary ?? '', 笔记: item.review?.notes ?? '' }))
  if (format === 'json') return new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' })
  const headers = ['比赛', '日期', '片段', '开始秒', '结束秒', '标签', '复盘状态', '判罚结论', '摘要', '笔记']
  const quote = (value: unknown) => `"${String(value).replaceAll('"', '""')}"`
  return new Blob(['\uFEFF', [headers.map(quote).join(','), ...rows.map(row => Object.values(row).map(quote).join(','))].join('\r\n')], { type: 'text/csv;charset=utf-8' })
}

export async function mockExportPackage(filters: Omit<T.SearchFilters, 'page' | 'page_size'>) {
  const active = Object.entries(filters).filter(([, value]) => value != null && value !== '')
  const params = new URLSearchParams(active.map(([key, value]) => [key, String(value)]))
  params.set('page_size', String(data.clips.length || 1))
  const items = search(params).items
  const entries = new Map<string, string | ArrayBuffer>()
  const ready = items.some(item => item.clip.status === 'ready')
  let demo: ArrayBuffer | undefined
  if (ready) {
    const response = await fetch('/mock-court.mp4')
    if (response.ok) demo = await response.arrayBuffer()
  }
  const safe = (part: string) => part.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-').slice(0, 32).replace(/^[ .]+|[ .]+$/g, '') || '_'
  const rows = items.map((item, index) => {
    const { match_brief: match, clip } = item
    let clip_filename: string | null = null
    if (clip.status === 'ready' && demo) {
      clip_filename = `clips/${String(index + 1).padStart(4, '0')}_${safe(match.match_date)}_${safe(`${match.home_team}VS${match.away_team}`)}_${safe(clip.title)}.mp4`
      entries.set(clip_filename, demo)
    }
    return { ...item, clip_filename }
  })
  const cell = (value: unknown) => `"${String(value ?? '').replaceAll('"', '""')}"`
  const csv = [
    ['比赛日期', '片段标题', '开始秒数', '结束秒数', '标签列表', '摘要', 'clip_filename'],
    ...rows.map(row => [row.match_brief.match_date, row.clip.title, row.clip.start_sec, row.clip.end_sec,
      row.review?.tags.map(tag => tag.name).join('、'), row.review?.summary, row.clip_filename]),
  ].map(row => row.map(cell).join(',')).join('\r\n')
  const missing = rows.filter(row => !row.clip_filename)
  entries.set('reviews.csv', '\uFEFF' + csv)
  entries.set('reviews.json', JSON.stringify(rows, null, 2))
  entries.set('README.txt', [
    'Mock 复盘教学包', `导出时间：${now()}`, `筛选条件：${JSON.stringify(Object.fromEntries(active))}`,
    `匹配片段总数：${rows.length}`, `打包 MP4 数：${rows.length - missing.length}`,
    'MP4 为合成演示源视频。复盘起止区间见清单。',
    ...missing.map(row => `缺失或未就绪：${row.clip.id}`),
  ].join('\n'))
  return mockZip(entries)
}
