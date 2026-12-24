export interface BatchReviewInput {
  clip_ids: string[]
  review_status: ReviewStatus | null
  call_result: CallResult | null
  add_tag_ids: string[]
  remove_tag_ids: string[]
}
export interface StorageSummary {
  data_dir: string
  files_dir?: string
  db_size_bytes: number
  total_files_bytes: number
  categories: { matches: number; clips: number; exports: number }
  matches: { match_id: string; match_date: string; event_name: string; home_team: string; away_team: string; storage_folder?: string; media_bytes: number; clip_bytes: number; total_bytes: number }[]
}
export interface FullBackupResult { target_dir: string; db_sha256: string; files_copied: number; total_bytes: number; integrity: string }
export interface OrphanReport { items: { relative_path: string; size_bytes: number; category: 'matches' | 'clips' }[]; total_bytes: number }
export const modelSlots = ['frame_mn10.onnx', 'ced_tiny.onnx', 'possession_det.onnx', 'wasb_ball.onnx'] as const
export type ModelSlot = typeof modelSlots[number]
export interface ModelStatus { slot: ModelSlot; installed: boolean; size_bytes: number; has_meta: boolean; sha256: string | null }

export type MatchFormat = '5v5' | '3v3'
export type OfficialRole = 'CC' | 'U1' | 'U2'
export type MediaType = 'video' | 'audio' | 'scoresheet' | 'doc'
export type RunType = 'whistle' | 'possession' | 'full'
export type RunStatus = 'queued' | 'running' | 'completed' | 'failed'
export type StartSource = 'ai_possession' | 'fallback' | 'manual'
export type EventStatus = 'pending' | 'confirmed' | 'clipped' | 'dismissed'
export type ReviewStatus = 'unreviewed' | 'reviewed' | 'flagged'
export type CallResult = '' | 'correct' | 'missed' | 'incorrect' | 'discuss'
export interface Tag { id: string; group_name: string; name: string; sort_order: number; is_builtin: boolean }
export interface TagGroup { group_name: string; tags: Tag[] }
export interface Referee { id: string; name: string; level: string; notes: string; match_count: number; created_at: string }
export interface MatchInput {
  match_format: MatchFormat; match_date: string; match_time: string; event_name: string; group_name: string
  game_number: string; home_team: string; away_team: string; score: string; winner: string; foul_counts: string
  tdu_notes: string; special_incidents: string; notes: string; officials: Partial<Record<OfficialRole, string>>
}
export interface MatchSummary extends Omit<MatchInput, 'officials'> {
  id: string; officials: Partial<Record<OfficialRole, { referee_id: string; name: string }>>
  storage_folder?: string; storage_path?: string
  media_count: number; clip_count: number; reviewed_clip_count: number; created_at: string; updated_at: string
}
export interface MediaFileOut {
  id: string; match_id: string; media_type: MediaType; original_name: string; display_name: string; file_size: number
  sha256: string; duration_sec: number | null; fps: number | null; width: number | null; height: number | null
  has_audio: boolean; has_waveform: boolean; camera_label: string; period_label: string; notes: string
  imported_at: string; stream_url: string; download_url: string; waveform_url: string | null
  source_mode?: 'managed' | 'linked'; external_path?: string | null
}
export interface MediaLinkInput {
  source_path: string; media_type?: MediaType | ''; camera_label?: string; period_label?: string; notes?: string
  auto_process?: boolean; auto_clip?: boolean
}
export interface Waveform { media_id: string; duration_sec: number; sample_interval_sec: number; peaks: number[] }
export interface DetectorInfo { name: string; version: string; kind: 'whistle' | 'possession' | 'reporting_end'; description: string; default_params: Record<string, unknown> }
export interface AnalysisRunOut {
  id: string; media_id: string; run_type: RunType; detector_name: string; detector_version: string; status: RunStatus
  progress: number; error_message: string; created_at: string; started_at: string | null; finished_at: string | null
}
export type WhistleSensitivity = 'conservative' | 'balanced' | 'sensitive'
export const sensitivityLabels: Record<WhistleSensitivity, string> = {
  conservative: '宁漏勿误（保守）',
  balanced: '均衡（推荐）',
  sensitive: '宁多勿漏（灵敏）',
}
export interface AnalysisInput {
  run_type: RunType; whistle_detector: string; possession_detector: string
  sensitivity?: WhistleSensitivity
  auto_clip?: boolean
  params: { pre_roll_sec: number; post_roll_sec: number }
}
export type EndSource = 'ai_reporting' | 'vlm_reporting' | 'fallback' | 'manual'
export type TableZone = [number, number, number, number]
export interface SearchWindow { center_sec: number; radius_sec: number; label: string }
export interface TargetedSearchInput { windows: SearchWindow[]; whistle_detector: string; sensitivity?: WhistleSensitivity }
export interface TargetedSearchOut { run: AnalysisRunOut; searched_windows: [number, number][]; items: WhistleEventOut[] }
export interface RefineBoundariesInput {
  event_ids: string[]
  possession_detector: string
  reporting_end_detector: string
  use_vlm: boolean
  table_zone?: TableZone
  pre_roll_sec: number
  post_roll_sec: number
  auto_clip: boolean
}
export interface PipelineDefaults {
  auto_process_on_upload: boolean; auto_clip_on_upload: boolean
  whistle_detector: string; possession_detector: string
  pre_roll_sec: number; post_roll_sec: number
  reporting_end_detector: string
  targeted_window_radius_sec: number
  vlm_base_url: string
  vlm_model: string
}
export interface PipelineDefaultsOut extends PipelineDefaults {
  resolved: { whistle_detector: string; possession_detector: string; reporting_end_detector: string; weights: Record<string, boolean>; vlm_configured: boolean }
}
export interface RunProgress {
  status: RunStatus; progress: number; message: string; events_count: number
  phase?: RunStatus | 'whistle' | 'possession' | 'clipping'
  clips_count?: number
}
export interface AutoUploadOptions { auto_process: boolean; auto_clip: boolean }
export interface MediaUploadResponse { duplicate: boolean; media: MediaFileOut; auto_run_id?: string | null }
export interface WhistleEventOut {
  id: string; run_id: string | null; media_id: string; source: 'auto' | 'manual'; whistle_time_sec: number
  confidence: number | null; suggested_start_sec: number; start_source: StartSource; suggested_end_sec: number; end_source: EndSource
  end_offset_sec: number; status: EventStatus; evidence: Record<string, unknown>; clip_id: string | null; created_at: string
}
export interface ReviewInput {
  review_status: ReviewStatus; call_result: CallResult; whistle_referee_id: string | null
  summary: string; notes: string; tag_ids: string[]
}
export interface ReviewOut extends ReviewInput {
  id: string; clip_id: string; whistle_referee_name: string | null; tags: Tag[]; revision_count: number; updated_at: string
}
export interface ReviewRevision { version: number; snapshot: Record<string, unknown>; created_at: string }
export interface ClipKeyframeOut {
  id: string; clip_id: string; frame_sec: number; caption: string; image_url: string; created_at: string
}
export interface ClipInput { match_id: string; media_id: string; whistle_event_id: string | null; title: string; start_sec: number; end_sec: number }
export interface ClipOut extends ClipInput { id: string; status: 'pending' | 'ready' | 'failed'; created_at: string; filename?: string; stream_url?: string; download_url?: string; thumbnail_url?: string }
export type ClipRecutInput = Pick<ClipInput, 'start_sec' | 'end_sec'> & { title?: string }
export type ClipRecutOut = ClipOut & { sha256: string }
// API_CONTRACT 未展开 ClipWithReviewOut；仅依赖 ClipOut 的核心字段，复盘从专用端点读取。
export interface ClipWithReviewOut extends ClipOut { review?: ReviewOut | null }
export interface ClipSearchItem {
  clip: ClipOut
  match_brief: { id?: string; match_date: string; event_name: string; home_team: string; away_team: string }
  whistle_event_brief: { whistle_time_sec: number; start_source: StartSource } | null
  review: ReviewOut | null
}
export interface SearchFilters {
  q?: string; match_id?: string; referee_id?: string; tag_id?: string; group_name?: string
  review_status?: ReviewStatus | ''; call_result?: CallResult; start_source?: StartSource | ''; page?: number; page_size?: number
}
export interface SearchResult { items: ClipSearchItem[]; total: number; page: number; page_size: number }
export interface StatsDateRange { date_from?: string; date_to?: string }
export type StatsFilters = StatsDateRange & { match_format?: MatchFormat | '' }
export type CallBreakdown = Record<Exclude<CallResult, ''> | 'unset', number>
export interface StatsTag { tag_id: string; group_name: string; name: string; count: number }
export interface MonthlyActivity { month: string; match_count: number; clip_count: number }
export interface StatsOverviewOut {
  match_count: number; format_breakdown: Record<MatchFormat, number>
  clip_count: number; reviewed_clip_count: number; flagged_clip_count: number; review_completion_rate: number
  call_result_breakdown: CallBreakdown; start_source_breakdown: Record<StartSource, number>
  top_tags: StatsTag[]; monthly_activity: MonthlyActivity[]
}
export interface RecentMatch {
  match_id: string; match_date: string; event_name: string; home_team: string; away_team: string
  role: OfficialRole; clip_count: number
}
export interface RefereeStatsOut {
  referee: Referee; match_count: number; role_breakdown: Record<OfficialRole, number>
  whistle_clip_count: number; reviewed_whistle_clip_count: number; call_result_breakdown: CallBreakdown
  top_tags: StatsTag[]; recent_matches: RecentMatch[]
}
export const reviewLabels: Record<ReviewStatus, string> = { unreviewed: '待复盘', reviewed: '已复盘', flagged: '疑难标星' }
export const callLabels: Record<CallResult, string> = { '': '未判定', correct: '判罚正确', missed: '漏判', incorrect: '错判', discuss: '待讨论' }
export interface LocalFilePickResult { cancelled: boolean; path: string | null }
export interface WhistleDatasetItem {
  match_id: string; match_label: string; media_id: string; display_name: string
  duration_sec: number | null; positive_count: number; hard_negative_count: number
}
export interface WhistleDatasetPreview {
  eligible_match_count: number; eligible_media_count: number
  total_positive_whistles: number; total_hard_negatives: number
  skipped_missing_media_count: number; items: WhistleDatasetItem[]
}
export const sourceLabels: Record<StartSource, string> = { ai_possession: 'AI 起点', fallback: '兜底窗口', manual: '人工调整' }

export type CaptureSourceMode = 'synthetic' | 'dshow' | 'v4l2' | 'rtsp' | 'file'
export type VideoEncoderKind = 'auto' | 'libx264' | 'h264_rkmpp'
export type LiveSessionState = 'idle' | 'starting' | 'running' | 'stopping' | 'error'

export interface LiveDevice {
  id: string
  label: string
  backend: string
}

export interface LiveDevicesOut {
  video_devices: LiveDevice[]
  audio_devices: LiveDevice[]
  supports_rkmpp: boolean
}

export interface LiveStartInput {
  match_id?: string | null
  source_mode?: CaptureSourceMode
  video_device?: string
  audio_device?: string
  encoder?: VideoEncoderKind
  record_full_match?: boolean
  pre_roll_sec?: number
  post_roll_sec?: number
  sensitivity?: WhistleSensitivity
  cooldown_sec?: number
}

export interface LiveTriggerInput {
  title?: string
  pre_roll_sec?: number | null
  post_roll_sec?: number | null
}

export interface LiveStatusOut {
  state: LiveSessionState
  session_id: string | null
  match_id: string | null
  media_id: string | null
  source_mode: CaptureSourceMode | null
  encoder: VideoEncoderKind | null
  record_full_match: boolean
  buffered_sec: number
  uptime_sec: number
  clips_count: number
  last_whistle_at: string | null
  error_message: string | null
}

export interface LiveClipOut extends ClipWithReviewOut {
  whistle_time_sec: number | null
  confidence: number | null
  is_manual_trigger: boolean
}

export interface LiveClipList {
  match_id: string | null
  items: LiveClipOut[]
}

export interface LiveDismissOut {
  clip_id: string
  whistle_event_id: string | null
  hard_negative_saved: boolean
  hard_negative_path: string | null
}

export interface LiveWhistleDetectedEvent {
  session_id: string
  event_id: string
  whistle_time_sec: number
  confidence: number | null
  scheduled_cut_at: string
}
