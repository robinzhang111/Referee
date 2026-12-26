from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


AgentBackendMode = Literal["mock", "vlm"]
AgentRunStatus = Literal["completed", "fallback", "failed"]
CallCategory = Literal["personal_foul", "blocking_foul", "charging_foul", "unsportsmanlike_foul",
                       "traveling", "goaltending", "illegal_screen", "out_of_bounds", "no_call", "other"]
PromotionDecision = Literal["BASELINE_ONLY", "PROMOTED", "REJECTED"]
DatasetSource = Literal["builtin_or_db", "builtin", "db", "custom"]
BadcaseFailureMode = Literal["tool_timeout_or_error", "rule_hallucination", "call_misclassification",
                             "boundary_drift_start", "boundary_drift_end", "low_confidence_fallback"]


class AgentStrategyConfig(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    strategy_id: str = Field(default="baseline_v1", min_length=1)
    prompt_version: str = "v1_concise"
    sample_fps: float = Field(default=1, gt=0)
    max_tool_steps: int = Field(default=4, ge=1)
    rag_top_k: int = Field(default=2, ge=0)


class AgentAnalyzeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    clip_id: str | None = Field(default=None, min_length=1)
    media_id: str | None = Field(default=None, min_length=1)
    event_id: str | None = None
    start_sec: float | None = Field(default=None, ge=0)
    end_sec: float | None = Field(default=None, gt=0)
    whistle_time_sec: float | None = Field(default=None, ge=0)
    query_hint: str = ""
    backend_mode: AgentBackendMode = "mock"
    strategy: AgentStrategyConfig = Field(default_factory=AgentStrategyConfig)

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if not self.clip_id and (not self.media_id or self.start_sec is None or self.end_sec is None):
            raise ValueError("请提供片段 ID 或完整媒体区间")
        if self.start_sec is not None and self.end_sec is not None and self.start_sec >= self.end_sec:
            raise ValueError("结束时间须大于开始时间")
        return self


class FibaRuleHit(BaseModel):
    rule_id: str
    article_no: str
    title: str
    category: str
    score: float
    snippet: str


class AgentTraceStep(BaseModel):
    step_index: int
    tool_name: Literal["sample_frames", "zoom_contact_region", "get_whistle_acoustic_meta", "search_fiba_rules"]
    args_summary: str
    result_summary: str
    latency_ms: float
    estimated_tokens: int
    retries: int
    status: Literal["ok", "error"]
    error_code: str | None


class TraceFields(BaseModel):
    trace_id: str
    clip_id: str | None
    media_id: str | None
    backend_mode: AgentBackendMode
    strategy_id: str
    status: AgentRunStatus
    predicted_call: CallCategory
    predicted_call_label: str
    confidence: float
    total_latency_ms: float
    estimated_tokens: int
    created_at: str


class AgentAnalyzeResponse(TraceFields):
    event_id: str | None
    suggested_start_sec: float
    suggested_end_sec: float
    cited_rules: list[FibaRuleHit]
    reasoning_zh: str
    steps: list[AgentTraceStep]


class AgentTraceSummary(TraceFields):
    step_count: int
    cited_rule_ids: list[str]


class AgentTraceListResponse(BaseModel):
    items: list[AgentTraceSummary]
    total: int


class BenchmarkSample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    sample_id: str = Field(min_length=1)
    clip_id: str | None = None
    media_id: str = Field(min_length=1)
    event_id: str | None = None
    gt_start_sec: float = Field(ge=0)
    gt_end_sec: float = Field(gt=0)
    whistle_time_sec: float | None = Field(default=None, ge=0)
    gt_call: CallCategory
    expected_rule_ids: list[str] = Field(default_factory=list)
    query_hint: str = ""
    is_critical: bool = False

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.gt_end_sec <= self.gt_start_sec:
            raise ValueError("基准区间无效")
        return self


class PromotionGateConfig(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    min_iou_delta: float = 0.01
    min_call_f1_delta: float = 0
    min_rule_grounding_delta: float = 0
    max_critical_regressions: int = Field(default=0, ge=0)


class EvalHarnessRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_name: str = "判罚策略评测"
    dataset_source: DatasetSource = "builtin_or_db"
    custom_samples: list[BenchmarkSample] | None = None
    backend_mode: AgentBackendMode = "mock"
    baseline_strategy: AgentStrategyConfig
    candidate_strategy: AgentStrategyConfig | None = None
    gate_config: PromotionGateConfig = Field(default_factory=PromotionGateConfig)

    @model_validator(mode="after")
    def validate_samples(self) -> Self:
        if self.dataset_source == "custom" and not self.custom_samples:
            raise ValueError("自定义基准集不能为空")
        if self.custom_samples and len({s.sample_id for s in self.custom_samples}) != len(self.custom_samples):
            raise ValueError("样本编号重复")
        return self


class EvalMetrics(BaseModel):
    mae_start_sec: float
    mae_end_sec: float
    mean_iou: float
    call_f1: float
    rule_grounding_rate: float
    avg_latency_ms: float
    avg_tokens: float


class EvalRegressionItem(BaseModel):
    sample_id: str
    is_critical: bool
    metric: str
    baseline_value: float
    candidate_value: float
    delta: float
    reason: str


class PromotionReport(BaseModel):
    decision: PromotionDecision
    reason: str
    net_improved: bool
    critical_regression_count: int
    regressions: list[EvalRegressionItem]


class FailureModeStat(BaseModel):
    mode: BadcaseFailureMode
    label: str
    count: int
    ratio: float
    sample_ids: list[str]


class BadcaseSummary(BaseModel):
    total_badcases: int
    badcase_rate: float
    failure_modes: list[FailureModeStat]


class BadcaseItem(BaseModel):
    sample_id: str
    clip_id: str | None
    trace_id: str
    strategy_id: str
    failure_modes: list[BadcaseFailureMode]
    primary_mode: BadcaseFailureMode
    gt_start_sec: float
    pred_start_sec: float
    gt_end_sec: float
    pred_end_sec: float
    iou: float
    gt_call: CallCategory
    pred_call: CallCategory
    confidence: float
    summary: str


class RunFields(BaseModel):
    run_id: str
    run_name: str
    dataset_source: DatasetSource
    sample_count: int
    created_at: str


class EvalHarnessRunDetail(RunFields):
    backend_mode: AgentBackendMode
    baseline_strategy: AgentStrategyConfig
    candidate_strategy: AgentStrategyConfig | None
    baseline_metrics: EvalMetrics
    candidate_metrics: EvalMetrics | None
    metric_deltas: EvalMetrics | None
    promotion: PromotionReport
    badcase_summary: BadcaseSummary
    badcases: list[BadcaseItem]


class EvalHarnessRunSummary(RunFields):
    baseline_strategy_id: str
    candidate_strategy_id: str | None
    decision: PromotionDecision
    baseline_mean_iou: float
    candidate_mean_iou: float | None
    baseline_call_f1: float
    candidate_call_f1: float | None
    total_badcases: int


class EvalHarnessRunListResponse(BaseModel):
    items: list[EvalHarnessRunSummary]
    total: int
