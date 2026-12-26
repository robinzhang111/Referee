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

/* ---------- Multimodal Agent & Eval Harness (feat/agent-eval-harness) ---------- */
export type AgentBackendMode = 'mock' | 'vlm'
export type AgentRunStatus = 'completed' | 'fallback' | 'failed'
export type StepStatus = 'ok' | 'error'
export type ToolName = 'sample_frames' | 'zoom_contact_region' | 'get_whistle_acoustic_meta' | 'search_fiba_rules'
export type CallCategory =
  | 'personal_foul'
  | 'blocking_foul'
  | 'charging_foul'
  | 'unsportsmanlike_foul'
  | 'traveling'
  | 'goaltending'
  | 'illegal_screen'
  | 'out_of_bounds'
  | 'no_call'
  | 'other'
export type BadcaseFailureMode =
  | 'boundary_drift_start'
  | 'boundary_drift_end'
  | 'tool_timeout_or_error'
  | 'rule_hallucination'
  | 'low_confidence_fallback'
  | 'call_misclassification'
export type PromotionDecision = 'PROMOTED' | 'REJECTED' | 'BASELINE_ONLY'

export interface AgentStrategyConfig {
  strategy_id: string
  prompt_version: string
  sample_fps: number
  max_tool_steps: number
  rag_top_k: number
}

export interface FibaRuleHit {
  rule_id: string
  article_no: string
  title: string
  category: string
  score: number
  snippet: string
}

export interface AgentTraceStep {
  step_index: number
  tool_name: ToolName | string
  args_summary: string
  result_summary: string
  latency_ms: number
  estimated_tokens: number
  retries: number
  status: StepStatus
  error_code: string | null
}

export interface AgentAnalyzeRequest {
  clip_id?: string | null
  media_id?: string | null
  event_id?: string | null
  start_sec?: number | null
  end_sec?: number | null
  whistle_time_sec?: number | null
  query_hint?: string
  backend_mode?: AgentBackendMode
  strategy?: Partial<AgentStrategyConfig>
}

export interface AgentAnalyzeResponse {
  trace_id: string
  clip_id: string | null
  media_id: string | null
  event_id: string | null
  backend_mode: AgentBackendMode
  strategy_id: string
  status: AgentRunStatus
  suggested_start_sec: number
  suggested_end_sec: number
  predicted_call: CallCategory | string
  predicted_call_label: string
  confidence: number
  cited_rules: FibaRuleHit[]
  reasoning_zh: string
  total_latency_ms: number
  estimated_tokens: number
  steps: AgentTraceStep[]
  created_at: string
}

export interface AgentTraceSummary {
  trace_id: string
  clip_id: string | null
  media_id: string | null
  backend_mode: AgentBackendMode
  strategy_id: string
  status: AgentRunStatus
  predicted_call: string
  predicted_call_label: string
  confidence: number
  step_count: number
  cited_rule_ids: string[]
  total_latency_ms: number
  estimated_tokens: number
  created_at: string
}

export interface AgentTraceListResponse {
  items: AgentTraceSummary[]
  total: number
}

export interface EvalMetrics {
  mae_start_sec: number
  mae_end_sec: number
  mean_iou: number
  call_f1: number
  rule_grounding_rate: number
  avg_latency_ms: number
  avg_tokens: number
}

export interface EvalRegressionItem {
  sample_id: string
  is_critical: boolean
  metric: string
  baseline_value: number
  candidate_value: number
  delta: number
  reason: string
}

export interface PromotionReport {
  decision: PromotionDecision
  reason: string
  net_improved: boolean
  critical_regression_count: number
  regressions: EvalRegressionItem[]
}

export interface FailureModeStat {
  mode: BadcaseFailureMode | string
  label: string
  count: number
  ratio: number
  sample_ids: string[]
}

export interface BadcaseSummary {
  total_badcases: number
  badcase_rate: number
  failure_modes: FailureModeStat[]
}

export interface BadcaseItem {
  sample_id: string
  clip_id: string | null
  trace_id: string
  strategy_id: string
  failure_modes: string[]
  primary_mode: string
  gt_start_sec: number
  pred_start_sec: number
  gt_end_sec: number
  pred_end_sec: number
  iou: number
  gt_call: string
  pred_call: string
  confidence: number
  summary: string
}

export interface PromotionGateConfig {
  min_iou_delta?: number
  min_call_f1_delta?: number
  min_rule_grounding_delta?: number
  max_critical_regressions?: number
}

export interface EvalHarnessRunRequest {
  run_name?: string
  dataset_source?: 'db' | 'builtin' | 'custom' | 'builtin_or_db'
  backend_mode?: AgentBackendMode
  baseline_strategy: AgentStrategyConfig
  candidate_strategy?: AgentStrategyConfig | null
  gate_config?: PromotionGateConfig
}

export interface EvalHarnessRunSummary {
  run_id: string
  run_name: string
  dataset_source: string
  sample_count: number
  baseline_strategy_id: string
  candidate_strategy_id: string | null
  decision: PromotionDecision
  baseline_mean_iou: number
  candidate_mean_iou: number | null
  baseline_call_f1: number
  candidate_call_f1: number | null
  total_badcases: number
  created_at: string
}

export interface EvalHarnessRunDetail {
  run_id: string
  run_name: string
  dataset_source: string
  sample_count: number
  backend_mode: AgentBackendMode
  baseline_strategy: AgentStrategyConfig
  candidate_strategy: AgentStrategyConfig | null
  baseline_metrics: EvalMetrics
  candidate_metrics: EvalMetrics | null
  metric_deltas: EvalMetrics | null
  promotion: PromotionReport
  badcase_summary: BadcaseSummary
  badcases: BadcaseItem[]
  created_at: string
}

export interface EvalHarnessRunListResponse {
  items: EvalHarnessRunSummary[]
  total: number
}

export const failureModeLabels: Record<string, string> = {
  boundary_drift_start: '起点边界漂移',
  boundary_drift_end: '终点边界漂移',
  tool_timeout_or_error: '工具超时或报错',
  rule_hallucination: '规则幻觉/未命中',
  low_confidence_fallback: '低置信度兜底',
  call_misclassification: '判罚类别误判',
}

export const promotionDecisionLabels: Record<PromotionDecision, string> = {
  PROMOTED: '已晋级 PROMOTED',
  REJECTED: '已拦截 REJECTED',
  BASELINE_ONLY: '仅基线 BASELINE_ONLY',
}

export const toolNameLabels: Record<string, string> = {
  get_whistle_acoustic_meta: '声学哨声元数据',
  sample_frames: '关键帧粗采样',
  zoom_contact_region: '接触区局部放大',
  search_fiba_rules: 'FIBA 规则 RAG',
}
