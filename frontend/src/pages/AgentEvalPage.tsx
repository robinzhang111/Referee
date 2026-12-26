import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Activity, AlertTriangle, Bot, CheckCircle2, Clock, Cpu, GitCompareArrows,
  Play, ShieldAlert, ShieldCheck, Sparkles, Wrench,
} from 'lucide-react'
import { api } from '../api'
import {
  failureModeLabels,
  promotionDecisionLabels,
  toolNameLabels,
  type AgentAnalyzeResponse,
  type AgentStrategyConfig,
  type AgentTraceSummary,
  type EvalHarnessRunDetail,
  type EvalHarnessRunSummary,
  type PromotionDecision,
} from '../types/api'
import { Alert, Loading, timeLabel, useAction, useResource } from '../components/ui'

type PanelTab = 'traces' | 'badcases' | 'evolve'

const DEFAULT_BASELINE: AgentStrategyConfig = {
  strategy_id: 'baseline_v1',
  prompt_version: 'v1_concise',
  sample_fps: 1.0,
  max_tool_steps: 4,
  rag_top_k: 2,
}

const DEFAULT_CANDIDATE: AgentStrategyConfig = {
  strategy_id: 'candidate_dense_v2',
  prompt_version: 'v2_rule_grounded',
  sample_fps: 2.0,
  max_tool_steps: 6,
  rag_top_k: 4,
}

function decisionClass(decision: PromotionDecision) {
  if (decision === 'PROMOTED') return 'agent-badge-promoted'
  if (decision === 'REJECTED') return 'agent-badge-rejected'
  return 'agent-badge-baseline'
}

function deltaBadge(delta: number, lowerIsBetter = false) {
  const improved = lowerIsBetter ? delta < 0 : delta > 0
  const degraded = lowerIsBetter ? delta > 0 : delta < 0
  const cls = improved ? 'delta-good' : degraded ? 'delta-bad' : 'delta-flat'
  const sign = delta > 0 ? '+' : ''
  return <span className={`delta-chip ${cls}`}>{sign}{delta}</span>
}

export default function AgentEvalPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTraceId = searchParams.get('trace_id') || ''
  const [tab, setTab] = useState<PanelTab>(initialTraceId ? 'traces' : 'evolve')

  const [statusFilter, setStatusFilter] = useState('')
  const [selectedTraceId, setSelectedTraceId] = useState(initialTraceId)
  const [selectedRunId, setSelectedRunId] = useState('')
  const [badcaseModeFilter, setBadcaseModeFilter] = useState('')

  // Quick Agent trigger form
  const [quickHint, setQuickHint] = useState('进攻方移动掩护撞倒防守队员')
  const [quickFps, setQuickFps] = useState('2.0')

  // A/B Evolve form
  const [runName, setRunName] = useState('策略自进化 A/B 回归')
  const [baseline, setBaseline] = useState<AgentStrategyConfig>(DEFAULT_BASELINE)
  const [candidate, setCandidate] = useState<AgentStrategyConfig>(DEFAULT_CANDIDATE)
  const [includeCandidate, setIncludeCandidate] = useState(true)

  const tracesRes = useResource(
    () => api.agentTraces({ limit: 50, status: statusFilter || undefined }),
    [statusFilter],
  )
  const runsRes = useResource(() => api.evalHarnessRuns({ limit: 30 }), [])

  const traceDetailRes = useResource(
    () => (selectedTraceId ? api.agentTrace(selectedTraceId) : Promise.resolve(null as AgentAnalyzeResponse | null)),
    [selectedTraceId],
  )
  const runDetailRes = useResource(
    () => (selectedRunId ? api.evalHarnessRun(selectedRunId) : Promise.resolve(null as EvalHarnessRunDetail | null)),
    [selectedRunId],
  )

  const analyzeAction = useAction()
  const evolveAction = useAction()

  // Auto-select first trace / run
  useEffect(() => {
    const items = tracesRes.data?.items ?? []
    if (!selectedTraceId && items.length > 0) {
      setSelectedTraceId(items[0].trace_id)
    }
  }, [tracesRes.data, selectedTraceId])

  useEffect(() => {
    const items = runsRes.data?.items ?? []
    if (!selectedRunId && items.length > 0) {
      setSelectedRunId(items[0].run_id)
    }
  }, [runsRes.data, selectedRunId])

  useEffect(() => {
    const qTrace = searchParams.get('trace_id')
    if (qTrace && qTrace !== selectedTraceId) {
      setSelectedTraceId(qTrace)
      setTab('traces')
    }
  }, [searchParams, selectedTraceId])

  const activeRun = runDetailRes.data
  const activeTrace = traceDetailRes.data
  const filteredBadcases = (activeRun?.badcases ?? []).filter(
    item => !badcaseModeFilter || item.failure_modes.includes(badcaseModeFilter),
  )

  async function handleQuickAnalyze() {
    await analyzeAction.run(async () => {
      const created = await api.analyzeClipWithAgent({
        media_id: 'media-1',
        start_sec: 12,
        end_sec: 27,
        whistle_time_sec: 24,
        query_hint: quickHint,
        backend_mode: 'mock',
        strategy: {
          strategy_id: `quick_${quickFps}fps`,
          prompt_version: 'v2_rule_grounded',
          sample_fps: Number(quickFps) || 2.0,
          max_tool_steps: 6,
          rag_top_k: 3,
        },
      })
      tracesRes.reload()
      setSelectedTraceId(created.trace_id)
      setTab('traces')
    })
  }

  async function handleRunHarness() {
    await evolveAction.run(async () => {
      const created = await api.runEvalHarness({
        run_name: runName,
        dataset_source: 'builtin_or_db',
        backend_mode: 'mock',
        baseline_strategy: baseline,
        candidate_strategy: includeCandidate ? candidate : null,
      })
      runsRes.reload()
      setSelectedRunId(created.run_id)
      setBadcaseModeFilter('')
    })
  }

  function jumpToTrace(traceId: string) {
    setSelectedTraceId(traceId)
    setSearchParams({ trace_id: traceId })
    setTab('traces')
  }

  return (
    <div className="agent-eval-page">
      <div className="page-head">
        <div>
          <span className="eyebrow">MULTIMODAL AGENT &amp; HARNESS SELF-EVOLUTION</span>
          <h1>多模态判罚 Agent 与 Harness 自进化看板</h1>
          <p className="muted">FIBA 规则 RAG · 4 原子工具全链路 Trace · Badcase 自动归因 · A/B 防退化准入门禁</p>
        </div>
        <div className="agent-tabs" role="tablist" aria-label="Agent 评测视图切换">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'evolve'}
            className={tab === 'evolve' ? 'primary' : ''}
            onClick={() => setTab('evolve')}
          >
            <GitCompareArrows size={15} /> Harness A/B 自进化
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'badcases'}
            className={tab === 'badcases' ? 'primary' : ''}
            onClick={() => setTab('badcases')}
          >
            <AlertTriangle size={15} /> Badcase 聚类归因
            {activeRun && <span className="count">{activeRun.badcase_summary.total_badcases}</span>}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'traces'}
            className={tab === 'traces' ? 'primary' : ''}
            onClick={() => setTab('traces')}
          >
            <Activity size={15} /> Agent Trace 透视
            {tracesRes.data && <span className="count">{tracesRes.data.total}</span>}
          </button>
        </div>
      </div>

      {/* Summary KPI strip */}
      <section className="agent-kpi-grid" aria-label="核心评测概览">
        <div className="card agent-kpi-card">
          <span className="muted">累计 Trace 链路</span>
          <strong>{tracesRes.data?.total ?? '—'}</strong>
          <span className="muted text-xs">JSONL 结构化落盘可追溯</span>
        </div>
        <div className="card agent-kpi-card">
          <span className="muted">当前评测 IoU</span>
          <strong>{activeRun ? (activeRun.candidate_metrics?.mean_iou ?? activeRun.baseline_metrics.mean_iou).toFixed(2) : '—'}</strong>
          <span className="muted text-xs">
            {activeRun?.metric_deltas ? <>较基线 {deltaBadge(activeRun.metric_deltas.mean_iou)}</> : '时间边界交并比'}
          </span>
        </div>
        <div className="card agent-kpi-card">
          <span className="muted">FIBA 规则命中率</span>
          <strong>{activeRun ? `${Math.round((activeRun.candidate_metrics?.rule_grounding_rate ?? activeRun.baseline_metrics.rule_grounding_rate) * 100)}%` : '—'}</strong>
          <span className="muted text-xs">零幻觉条款校验</span>
        </div>
        <div className="card agent-kpi-card">
          <span className="muted">最新准入判定</span>
          <div>
            {activeRun
              ? <span className={`agent-badge ${decisionClass(activeRun.promotion.decision)}`}>{promotionDecisionLabels[activeRun.promotion.decision]}</span>
              : <strong>—</strong>}
          </div>
          <span className="muted text-xs">关键回归子集零退化门禁</span>
        </div>
      </section>

      {/* TAB 1: HARNESS SELF-EVOLUTION A/B */}
      {tab === 'evolve' && (
        <div className="agent-split-grid">
          <section className="card agent-panel" aria-label="策略配置与运行">
            <div className="agent-panel-head">
              <h2><Sparkles size={17} /> 发起策略 A/B 回归评测</h2>
            </div>
            <form
              className="agent-form"
              onSubmit={e => {
                e.preventDefault()
                void handleRunHarness()
              }}
            >
              <label>
                评测任务名称
                <input value={runName} onChange={e => setRunName(e.target.value)} required />
              </label>

              <fieldset className="agent-fieldset">
                <legend>Baseline 基线策略</legend>
                <div className="form-grid">
                  <label>
                    策略 ID
                    <input value={baseline.strategy_id} onChange={e => setBaseline({ ...baseline, strategy_id: e.target.value })} />
                  </label>
                  <label>
                    抽帧 FPS
                    <input
                      type="number"
                      step="0.5"
                      min="0.5"
                      max="6"
                      value={baseline.sample_fps}
                      onChange={e => setBaseline({ ...baseline, sample_fps: Number(e.target.value) })}
                    />
                  </label>
                  <label>
                    最大工具步数
                    <input
                      type="number"
                      min="1"
                      max="12"
                      value={baseline.max_tool_steps}
                      onChange={e => setBaseline({ ...baseline, max_tool_steps: Number(e.target.value) })}
                    />
                  </label>
                  <label>
                    RAG Top-K
                    <input
                      type="number"
                      min="0"
                      max="10"
                      value={baseline.rag_top_k}
                      onChange={e => setBaseline({ ...baseline, rag_top_k: Number(e.target.value) })}
                    />
                  </label>
                </div>
              </fieldset>

              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={includeCandidate}
                  onChange={e => setIncludeCandidate(e.target.checked)}
                />
                <span>启用 Candidate 候选策略 A/B 对比与准入门禁</span>
              </label>

              {includeCandidate && (
                <fieldset className="agent-fieldset">
                  <legend>Candidate 候选策略</legend>
                  <div className="form-grid">
                    <label>
                      候选策略 ID
                      <input value={candidate.strategy_id} onChange={e => setCandidate({ ...candidate, strategy_id: e.target.value })} />
                    </label>
                    <label>
                      候选抽帧 FPS
                      <input
                        aria-label="候选抽帧 FPS"
                        type="number"
                        step="0.5"
                        min="0.5"
                        max="6"
                        value={candidate.sample_fps}
                        onChange={e => setCandidate({ ...candidate, sample_fps: Number(e.target.value) })}
                      />
                    </label>
                    <label>
                      候选最大步数
                      <input
                        aria-label="候选最大步数"
                        type="number"
                        min="1"
                        max="12"
                        value={candidate.max_tool_steps}
                        onChange={e => setCandidate({ ...candidate, max_tool_steps: Number(e.target.value) })}
                      />
                    </label>
                    <label>
                      候选 RAG Top-K
                      <input
                        aria-label="候选 RAG Top-K"
                        type="number"
                        min="0"
                        max="10"
                        value={candidate.rag_top_k}
                        onChange={e => setCandidate({ ...candidate, rag_top_k: Number(e.target.value) })}
                      />
                    </label>
                  </div>
                </fieldset>
              )}

              <Alert message={evolveAction.error} />
              <button type="submit" className="primary" disabled={evolveAction.busy}>
                <Play size={15} /> {evolveAction.busy ? '正在运行基准评测…' : '运行 Harness 自进化评测'}
              </button>
            </form>

            <div className="agent-history-list">
              <h3>历史评测记录</h3>
              <Alert message={runsRes.error} retry={runsRes.reload} />
              {runsRes.loading && <Loading />}
              {(runsRes.data?.items ?? []).map((item: EvalHarnessRunSummary) => (
                <button
                  key={item.run_id}
                  type="button"
                  className={`agent-list-item ${selectedRunId === item.run_id ? 'active' : ''}`}
                  onClick={() => setSelectedRunId(item.run_id)}
                >
                  <div className="agent-list-row">
                    <strong>{item.run_name}</strong>
                    <span className={`agent-badge ${decisionClass(item.decision)}`}>{promotionDecisionLabels[item.decision]}</span>
                  </div>
                  <div className="muted text-xs">
                    {item.baseline_strategy_id}{item.candidate_strategy_id ? ` vs ${item.candidate_strategy_id}` : ''} · {item.sample_count} 样本 · Badcase {item.total_badcases}
                  </div>
                </button>
              ))}
            </div>
          </section>

          <section className="card agent-panel" aria-label="A/B 指标对比与准入结论">
            <Alert message={runDetailRes.error} retry={runDetailRes.reload} />
            {runDetailRes.loading && <Loading />}
            {!activeRun && !runDetailRes.loading && <div className="empty">请选择或发起一次 Harness 评测。</div>}
            {activeRun && (
              <>
                <div className="agent-panel-head">
                  <div>
                    <h2>{activeRun.run_name}</h2>
                    <span className="muted text-xs">
                      Run ID: {activeRun.run_id} · 数据源：{activeRun.dataset_source} · {activeRun.sample_count} 条基准样本
                    </span>
                  </div>
                  <span className={`agent-badge ${decisionClass(activeRun.promotion.decision)}`}>
                    {activeRun.promotion.decision === 'PROMOTED' ? <ShieldCheck size={14} /> : <ShieldAlert size={14} />}
                    {promotionDecisionLabels[activeRun.promotion.decision]}
                  </span>
                </div>

                <div className={`agent-gate-banner ${decisionClass(activeRun.promotion.decision)}`}>
                  <strong>准入门禁判定结论：</strong>
                  <span>{activeRun.promotion.reason}</span>
                </div>

                <div className="table-wrap">
                  <table className="agent-metrics-table">
                    <thead>
                      <tr>
                        <th>评测指标</th>
                        <th>Baseline ({activeRun.baseline_strategy.strategy_id})</th>
                        <th>Candidate ({activeRun.candidate_strategy?.strategy_id ?? '—'})</th>
                        <th>A/B 差值</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td>起点误差 MAE_start (秒 ↓)</td>
                        <td>{activeRun.baseline_metrics.mae_start_sec.toFixed(2)}s</td>
                        <td>{activeRun.candidate_metrics ? `${activeRun.candidate_metrics.mae_start_sec.toFixed(2)}s` : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.mae_start_sec, true) : '—'}</td>
                      </tr>
                      <tr>
                        <td>终点误差 MAE_end (秒 ↓)</td>
                        <td>{activeRun.baseline_metrics.mae_end_sec.toFixed(2)}s</td>
                        <td>{activeRun.candidate_metrics ? `${activeRun.candidate_metrics.mae_end_sec.toFixed(2)}s` : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.mae_end_sec, true) : '—'}</td>
                      </tr>
                      <tr>
                        <td>时间区间 IoU (↑)</td>
                        <td>{activeRun.baseline_metrics.mean_iou.toFixed(2)}</td>
                        <td>{activeRun.candidate_metrics ? activeRun.candidate_metrics.mean_iou.toFixed(2) : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.mean_iou, false) : '—'}</td>
                      </tr>
                      <tr>
                        <td>判罚类别 F1 (↑)</td>
                        <td>{activeRun.baseline_metrics.call_f1.toFixed(2)}</td>
                        <td>{activeRun.candidate_metrics ? activeRun.candidate_metrics.call_f1.toFixed(2) : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.call_f1, false) : '—'}</td>
                      </tr>
                      <tr>
                        <td>FIBA 规则合法率 (↑)</td>
                        <td>{Math.round(activeRun.baseline_metrics.rule_grounding_rate * 100)}%</td>
                        <td>{activeRun.candidate_metrics ? `${Math.round(activeRun.candidate_metrics.rule_grounding_rate * 100)}%` : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.rule_grounding_rate, false) : '—'}</td>
                      </tr>
                      <tr>
                        <td>平均耗时 (ms ↓)</td>
                        <td>{activeRun.baseline_metrics.avg_latency_ms.toFixed(1)} ms</td>
                        <td>{activeRun.candidate_metrics ? `${activeRun.candidate_metrics.avg_latency_ms.toFixed(1)} ms` : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.avg_latency_ms, true) : '—'}</td>
                      </tr>
                      <tr>
                        <td>平均 Token 消耗 (↓)</td>
                        <td>{Math.round(activeRun.baseline_metrics.avg_tokens)}</td>
                        <td>{activeRun.candidate_metrics ? Math.round(activeRun.candidate_metrics.avg_tokens) : '—'}</td>
                        <td>{activeRun.metric_deltas ? deltaBadge(activeRun.metric_deltas.avg_tokens, true) : '—'}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {activeRun.promotion.regressions.length > 0 && (
                  <div className="agent-regressions">
                    <h3><ShieldAlert size={16} /> 关键回归退化明细（拦截依据）</h3>
                    {activeRun.promotion.regressions.map((reg, idx) => (
                      <div key={`${reg.sample_id}-${idx}`} className="agent-regression-card">
                        <strong>样本 {reg.sample_id}{reg.is_critical ? ' · 关键回归子集' : ''}</strong>
                        <span className="muted">{reg.metric}: {reg.baseline_value} → {reg.candidate_value} ({reg.delta})</span>
                        <p>{reg.reason}</p>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {/* TAB 2: BADCASE CLUSTERING */}
      {tab === 'badcases' && (
        <div className="agent-badcase-view">
          {!activeRun ? (
            <div className="empty">请先在「Harness A/B 自进化」中运行或选择一次评测。</div>
          ) : (
            <>
              <section className="card agent-panel" aria-label="Badcase 失败模式聚类分布">
                <div className="agent-panel-head">
                  <h2><AlertTriangle size={17} /> Badcase 失败模式分布（{activeRun.run_name}）</h2>
                  <div className="flex items-center gap-2">
                    <span className="muted text-sm">
                      Badcase 总数：{activeRun.badcase_summary.total_badcases} / {activeRun.sample_count}（占比 {Math.round(activeRun.badcase_summary.badcase_rate * 100)}%）
                    </span>
                    {badcaseModeFilter && (
                      <button type="button" onClick={() => setBadcaseModeFilter('')}>显示全部模式</button>
                    )}
                  </div>
                </div>
                <div className="agent-mode-grid">
                  {activeRun.badcase_summary.failure_modes.map(stat => (
                    <button
                      key={stat.mode}
                      type="button"
                      className={`agent-mode-card ${badcaseModeFilter === stat.mode ? 'active' : ''}`}
                      onClick={() => setBadcaseModeFilter(prev => (prev === stat.mode ? '' : stat.mode))}
                    >
                      <div className="agent-list-row">
                        <strong>{stat.label || failureModeLabels[stat.mode] || stat.mode}</strong>
                        <span className="badge">{stat.count} 条 · {Math.round(stat.ratio * 100)}%</span>
                      </div>
                      <div className="agent-bar-track">
                        <div className="agent-bar-fill" style={{ width: `${Math.max(8, Math.round(stat.ratio * 100))}%` }} />
                      </div>
                      <span className="muted text-xs">样本：{stat.sample_ids.join(', ')}</span>
                    </button>
                  ))}
                  {activeRun.badcase_summary.failure_modes.length === 0 && (
                    <div className="empty">本次评测零 Badcase 🎉</div>
                  )}
                </div>
              </section>

              <section className="card agent-panel" aria-label="Badcase 样本明细">
                <h3>Badcase 归因明细（{filteredBadcases.length} 条）</h3>
                <div className="agent-badcase-list">
                  {filteredBadcases.map(item => (
                    <article key={`${item.sample_id}-${item.trace_id}`} className="agent-badcase-item">
                      <div className="agent-list-row">
                        <div>
                          <strong>样本 {item.sample_id}</strong>
                          <span className="muted text-xs"> · 策略 {item.strategy_id} · IoU {item.iou.toFixed(2)} · 置信度 {Math.round(item.confidence * 100)}%</span>
                        </div>
                        <button type="button" onClick={() => jumpToTrace(item.trace_id)}>
                          <Activity size={14} /> 查看关联 Trace
                        </button>
                      </div>
                      <div className="agent-tag-row">
                        {item.failure_modes.map(mode => (
                          <span key={mode} className="agent-badge agent-badge-rejected">
                            {failureModeLabels[mode] ?? mode}
                          </span>
                        ))}
                      </div>
                      <div className="muted text-xs">
                        GT [{timeLabel(item.gt_start_sec)} – {timeLabel(item.gt_end_sec)}] ({item.gt_call}) vs 预测 [{timeLabel(item.pred_start_sec)} – {timeLabel(item.pred_end_sec)}] ({item.pred_call})
                      </div>
                      <p>{item.summary}</p>
                    </article>
                  ))}
                </div>
              </section>
            </>
          )}
        </div>
      )}

      {/* TAB 3: AGENT TRACE INSPECTOR */}
      {tab === 'traces' && (
        <div className="agent-split-grid">
          <section className="card agent-panel" aria-label="Agent Trace 列表">
            <div className="agent-panel-head">
              <h2><Bot size={17} /> Trace 列表</h2>
              <select aria-label="按状态筛选 Trace" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
                <option value="">全部状态</option>
                <option value="completed">completed</option>
                <option value="fallback">fallback</option>
                <option value="failed">failed</option>
              </select>
            </div>

            <form
              className="agent-quick-run"
              onSubmit={e => {
                e.preventDefault()
                void handleQuickAnalyze()
              }}
            >
              <label>
                快速触发 Agent 研判提示
                <input value={quickHint} onChange={e => setQuickHint(e.target.value)} placeholder="输入判罚描述或规则关键词" />
              </label>
              <div className="flex items-end gap-2">
                <label className="flex-1">
                  抽帧 FPS
                  <input type="number" step="0.5" min="0.5" max="4" value={quickFps} onChange={e => setQuickFps(e.target.value)} />
                </label>
                <button type="submit" className="primary" disabled={analyzeAction.busy}>
                  <Sparkles size={14} /> {analyzeAction.busy ? '研判中…' : '触发研判'}
                </button>
              </div>
              <Alert message={analyzeAction.error} />
            </form>

            <Alert message={tracesRes.error} retry={tracesRes.reload} />
            {tracesRes.loading && <Loading />}
            <div className="agent-history-list">
              {(tracesRes.data?.items ?? []).map((item: AgentTraceSummary) => (
                <button
                  key={item.trace_id}
                  type="button"
                  className={`agent-list-item ${selectedTraceId === item.trace_id ? 'active' : ''}`}
                  onClick={() => setSelectedTraceId(item.trace_id)}
                >
                  <div className="agent-list-row">
                    <strong>{item.predicted_call_label}</strong>
                    <span className={`agent-badge ${item.status === 'completed' ? 'agent-badge-promoted' : 'agent-badge-rejected'}`}>
                      {item.status}
                    </span>
                  </div>
                  <div className="muted text-xs">
                    {item.trace_id} · {item.strategy_id} · {item.step_count} 步 · {item.total_latency_ms}ms
                  </div>
                </button>
              ))}
            </div>
          </section>

          <section className="card agent-panel" aria-label="Trace 全链路调用详情">
            <Alert message={traceDetailRes.error} retry={traceDetailRes.reload} />
            {traceDetailRes.loading && <Loading />}
            {!activeTrace && !traceDetailRes.loading && <div className="empty">请选择左侧一条 Trace 查看完整调用链。</div>}
            {activeTrace && (
              <>
                <div className="agent-panel-head">
                  <div>
                    <h2>{activeTrace.predicted_call_label}（置信度 {Math.round(activeTrace.confidence * 100)}%）</h2>
                    <span className="muted text-xs">
                      Trace: {activeTrace.trace_id} · 策略：{activeTrace.strategy_id} · 后端：{activeTrace.backend_mode}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-xs muted">
                    <span><Clock size={13} /> {activeTrace.total_latency_ms} ms</span>
                    <span><Cpu size={13} /> {activeTrace.estimated_tokens} tokens</span>
                  </div>
                </div>

                <div className="agent-reasoning-box">
                  <div className="muted text-xs">
                    建议区间：{timeLabel(activeTrace.suggested_start_sec)} – {timeLabel(activeTrace.suggested_end_sec)}
                  </div>
                  <p>{activeTrace.reasoning_zh}</p>
                  {activeTrace.cited_rules.length > 0 && (
                    <div className="agent-rules-list">
                      {activeTrace.cited_rules.map(rule => (
                        <div key={rule.rule_id} className="agent-rule-chip">
                          <strong>{rule.rule_id} · {rule.article_no} {rule.title}</strong>
                          <span className="muted text-xs">相关度 {(rule.score * 100).toFixed(0)}%</span>
                          <p className="muted text-xs">{rule.snippet}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <h3><Wrench size={15} /> Tool Calling 执行时间轴（{activeTrace.steps.length} 步）</h3>
                <ol className="agent-trace-timeline">
                  {activeTrace.steps.map(step => (
                    <li key={step.step_index} className={`agent-trace-step ${step.status === 'error' ? 'is-error' : ''}`}>
                      <div className="agent-list-row">
                        <strong>
                          #{step.step_index} {toolNameLabels[step.tool_name] ?? step.tool_name}
                          <code className="agent-code-tag">{step.tool_name}</code>
                        </strong>
                        <span className="muted text-xs">
                          {step.status === 'ok' ? <CheckCircle2 size={13} /> : <AlertTriangle size={13} />}
                          {' '}{step.latency_ms}ms · {step.estimated_tokens} tok{step.retries > 0 ? ` · 重试 ${step.retries}` : ''}
                        </span>
                      </div>
                      <div className="muted text-xs">入参：<code>{step.args_summary}</code></div>
                      <div className="text-sm">出参：{step.result_summary}</div>
                      {step.error_code && <div className="alert">错误码：{step.error_code}</div>}
                    </li>
                  ))}
                </ol>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
