import type * as T from '../types/api'
import { ApiError } from './client'

let seq = 200
const nextId = (prefix: string) => `${prefix}_${++seq}`
const nowIso = () => new Date().toISOString()

const MOCK_RULES: Record<string, T.FibaRuleHit> = {
  'FIBA-33.7': {
    rule_id: 'FIBA-33.7',
    article_no: '第33.7条',
    title: '掩护：合法与非法',
    category: '犯规',
    score: 0.93,
    snippet: '掩护队员在发生身体接触时必须保持静止（双脚着地）且留出合理距离与时间。',
  },
  'FIBA-33.4': {
    rule_id: 'FIBA-33.4',
    article_no: '第33.4条',
    title: '阻挡与带球撞人',
    category: '犯规',
    score: 0.91,
    snippet: '防守队员必须先建立合法防守位置，否则与持球人的接触构成阻挡犯规。',
  },
  'FIBA-25': {
    rule_id: 'FIBA-25',
    article_no: '第25条',
    title: '带球走违例',
    category: '违例',
    score: 0.95,
    snippet: '确立中枢脚后，在球离手开始运球前中枢脚不得抬起并重新落回地面。',
  },
  'FIBA-37': {
    rule_id: 'FIBA-37',
    article_no: '第37条',
    title: '违体犯规',
    category: '犯规',
    score: 0.89,
    snippet: '非合理尝试在规则精神与意图范围内直接抢球而造成的过分或破坏性接触。',
  },
  'FIBA-33.1': {
    rule_id: 'FIBA-33.1',
    article_no: '第33.1条',
    title: '圆柱体原则',
    category: '基本原则',
    score: 0.87,
    snippet: '队员拥有其地面位置及其上方垂直空间的合法圆柱体，不得侵入对手圆柱体造成接触。',
  },
}

function seedTraces(): T.AgentAnalyzeResponse[] {
  const t1: T.AgentAnalyzeResponse = {
    trace_id: 'trc_mock_001',
    clip_id: 'clip-0-0',
    media_id: 'media-1',
    event_id: 'event-0-0',
    backend_mode: 'mock',
    strategy_id: 'candidate_dense_v2',
    status: 'completed',
    suggested_start_sec: 12.2,
    suggested_end_sec: 26.8,
    predicted_call: 'illegal_screen',
    predicted_call_label: '非法掩护',
    confidence: 0.91,
    cited_rules: [MOCK_RULES['FIBA-33.7'], MOCK_RULES['FIBA-33.1']],
    reasoning_zh: '经 2.0fps 粗采样与接触区局部放大研判，进攻方掩护队员在接触瞬间仍有横向滑步，侵入防守队员圆柱体，符合 FIBA 第33.7条非法掩护要件。',
    total_latency_ms: 48,
    estimated_tokens: 680,
    steps: [
      {
        step_index: 1,
        tool_name: 'get_whistle_acoustic_meta',
        args_summary: '{"event_id": "event-0-0"}',
        result_summary: 'whistle=24.0s, conf=0.96, start_source=fallback',
        latency_ms: 5,
        estimated_tokens: 110,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 2,
        tool_name: 'sample_frames',
        args_summary: '{"media_id": "media-1", "start_sec": 12.0, "end_sec": 27.0, "fps": 2.0}',
        result_summary: 'sampled 30 frames, peak_motion=22.4s',
        latency_ms: 18,
        estimated_tokens: 230,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 3,
        tool_name: 'zoom_contact_region',
        args_summary: '{"media_id": "media-1", "time_sec": 22.4, "bbox": [0.32, 0.28, 0.68, 0.78]}',
        result_summary: 'contact_focus=torso_screen, lateral_shift=detected',
        latency_ms: 16,
        estimated_tokens: 195,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 4,
        tool_name: 'search_fiba_rules',
        args_summary: '{"query": "移动掩护 非法接触 圆柱体", "top_k": 3}',
        result_summary: 'matched FIBA-33.7 (0.93), FIBA-33.1 (0.87)',
        latency_ms: 9,
        estimated_tokens: 145,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
    ],
    created_at: '2026-12-26T10:15:00+08:00',
  }

  const t2: T.AgentAnalyzeResponse = {
    trace_id: 'trc_mock_002',
    clip_id: 'clip-0-1',
    media_id: 'media-1',
    event_id: 'event-0-1',
    backend_mode: 'mock',
    strategy_id: 'baseline_v1',
    status: 'fallback',
    suggested_start_sec: 48.2,
    suggested_end_sec: 61.4,
    predicted_call: 'traveling',
    predicted_call_label: '带球走违例',
    confidence: 0.51,
    cited_rules: [MOCK_RULES['FIBA-25']],
    reasoning_zh: '粗采样帧率偏低（1.0fps）导致中枢脚起落瞬间模糊，触发低置信度兜底，建议提高采样帧率至 2.0fps 复核。',
    total_latency_ms: 34,
    estimated_tokens: 460,
    steps: [
      {
        step_index: 1,
        tool_name: 'get_whistle_acoustic_meta',
        args_summary: '{"event_id": "event-0-1"}',
        result_summary: 'whistle=58.0s, conf=0.89',
        latency_ms: 4,
        estimated_tokens: 105,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 2,
        tool_name: 'sample_frames',
        args_summary: '{"media_id": "media-1", "start_sec": 46.0, "end_sec": 61.0, "fps": 1.0}',
        result_summary: 'sampled 15 frames, low_temporal_resolution',
        latency_ms: 14,
        estimated_tokens: 165,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 3,
        tool_name: 'zoom_contact_region',
        args_summary: '{"media_id": "media-1", "time_sec": 56.5, "bbox": [0.4, 0.5, 0.7, 0.92]}',
        result_summary: 'pivot_foot_blur, confidence=0.51',
        latency_ms: 10,
        estimated_tokens: 110,
        retries: 1,
        status: 'ok',
        error_code: null,
      },
      {
        step_index: 4,
        tool_name: 'search_fiba_rules',
        args_summary: '{"query": "中枢脚 带球走", "top_k": 2}',
        result_summary: 'matched FIBA-25 (0.95)',
        latency_ms: 6,
        estimated_tokens: 80,
        retries: 0,
        status: 'ok',
        error_code: null,
      },
    ],
    created_at: '2026-12-26T09:42:00+08:00',
  }

  return [t1, t2]
}

function seedRuns(): T.EvalHarnessRunDetail[] {
  const promoted: T.EvalHarnessRunDetail = {
    run_id: 'eval_mock_001',
    run_name: '高帧率 + 规则增强策略 A/B 回归',
    dataset_source: 'builtin',
    sample_count: 8,
    backend_mode: 'mock',
    baseline_strategy: {
      strategy_id: 'baseline_v1',
      prompt_version: 'v1_concise',
      sample_fps: 1.0,
      max_tool_steps: 4,
      rag_top_k: 2,
    },
    candidate_strategy: {
      strategy_id: 'candidate_dense_v2',
      prompt_version: 'v2_rule_grounded',
      sample_fps: 2.0,
      max_tool_steps: 6,
      rag_top_k: 4,
    },
    baseline_metrics: {
      mae_start_sec: 1.24,
      mae_end_sec: 0.98,
      mean_iou: 0.76,
      call_f1: 0.75,
      rule_grounding_rate: 0.88,
      avg_latency_ms: 36.2,
      avg_tokens: 510,
    },
    candidate_metrics: {
      mae_start_sec: 0.62,
      mae_end_sec: 0.54,
      mean_iou: 0.89,
      call_f1: 0.88,
      rule_grounding_rate: 1.0,
      avg_latency_ms: 48.5,
      avg_tokens: 675,
    },
    metric_deltas: {
      mae_start_sec: -0.62,
      mae_end_sec: -0.44,
      mean_iou: 0.13,
      call_f1: 0.13,
      rule_grounding_rate: 0.12,
      avg_latency_ms: 12.3,
      avg_tokens: 165,
    },
    promotion: {
      decision: 'PROMOTED',
      reason: '全量核心指标净提升（IoU +0.13、F1 +0.13、规则命中率 +0.12），且 3 条关键回归子集零退化。',
      net_improved: true,
      critical_regression_count: 0,
      regressions: [],
    },
    badcase_summary: {
      total_badcases: 2,
      badcase_rate: 0.25,
      failure_modes: [
        { mode: 'boundary_drift_start', label: '起点边界漂移', count: 1, ratio: 0.5, sample_ids: ['s_02'] },
        { mode: 'low_confidence_fallback', label: '低置信度兜底', count: 1, ratio: 0.5, sample_ids: ['s_05'] },
      ],
    },
    badcases: [
      {
        sample_id: 's_02',
        clip_id: 'clip-0-1',
        trace_id: 'trc_mock_002',
        strategy_id: 'baseline_v1',
        failure_modes: ['boundary_drift_start', 'low_confidence_fallback'],
        primary_mode: 'boundary_drift_start',
        gt_start_sec: 46.0,
        pred_start_sec: 48.2,
        gt_end_sec: 61.0,
        pred_end_sec: 61.4,
        iou: 0.82,
        gt_call: 'traveling',
        pred_call: 'traveling',
        confidence: 0.51,
        summary: '起点滞后 2.20s 且触发低置信度兜底，建议提高粗采样帧率至 2.0fps。',
      },
      {
        sample_id: 's_05',
        clip_id: 'clip-0-0',
        trace_id: 'trc_mock_001',
        strategy_id: 'baseline_v1',
        failure_modes: ['low_confidence_fallback'],
        primary_mode: 'low_confidence_fallback',
        gt_start_sec: 12.0,
        pred_start_sec: 12.6,
        gt_end_sec: 27.0,
        pred_end_sec: 27.2,
        iou: 0.91,
        gt_call: 'illegal_screen',
        pred_call: 'illegal_screen',
        confidence: 0.53,
        summary: '工具步数受限导致接触区放大置信度偏低，建议放宽 max_tool_steps >= 6。',
      },
    ],
    created_at: '2026-12-26T10:30:00+08:00',
  }

  return [promoted]
}

let traces: T.AgentAnalyzeResponse[] = seedTraces()
let runs: T.EvalHarnessRunDetail[] = seedRuns()

export function resetMockAgentEval() {
  seq = 200
  traces = seedTraces()
  runs = seedRuns()
}

function toTraceSummary(item: T.AgentAnalyzeResponse): T.AgentTraceSummary {
  return {
    trace_id: item.trace_id,
    clip_id: item.clip_id,
    media_id: item.media_id,
    backend_mode: item.backend_mode,
    strategy_id: item.strategy_id,
    status: item.status,
    predicted_call: item.predicted_call,
    predicted_call_label: item.predicted_call_label,
    confidence: item.confidence,
    step_count: item.steps.length,
    cited_rule_ids: item.cited_rules.map(r => r.rule_id),
    total_latency_ms: item.total_latency_ms,
    estimated_tokens: item.estimated_tokens,
    created_at: item.created_at,
  }
}

function toRunSummary(item: T.EvalHarnessRunDetail): T.EvalHarnessRunSummary {
  return {
    run_id: item.run_id,
    run_name: item.run_name,
    dataset_source: item.dataset_source,
    sample_count: item.sample_count,
    baseline_strategy_id: item.baseline_strategy.strategy_id,
    candidate_strategy_id: item.candidate_strategy?.strategy_id ?? null,
    decision: item.promotion.decision,
    baseline_mean_iou: item.baseline_metrics.mean_iou,
    candidate_mean_iou: item.candidate_metrics?.mean_iou ?? null,
    baseline_call_f1: item.baseline_metrics.call_f1,
    candidate_call_f1: item.candidate_metrics?.call_f1 ?? null,
    total_badcases: item.badcase_summary.total_badcases,
    created_at: item.created_at,
  }
}

export function routeAgentEval(
  parts: string[],
  method: string,
  params: URLSearchParams,
  body: Record<string, unknown>,
  clips: T.ClipOut[],
): { handled: true; result: unknown } | { handled: false } {
  const [resource, key, sub] = parts

  if (resource === 'agent') {
    if (key === 'analyze-clip' && method === 'POST') {
      const req = body as unknown as T.AgentAnalyzeRequest
      const clip = req.clip_id ? clips.find(c => c.id === req.clip_id) : undefined
      if (req.clip_id && !clip && !req.media_id) {
        throw new ApiError(404, '片段不存在')
      }
      const start = req.start_sec ?? clip?.start_sec ?? 10.0
      const end = req.end_sec ?? clip?.end_sec ?? 24.0
      const strategy = {
        strategy_id: req.strategy?.strategy_id ?? 'candidate_dense_v2',
        prompt_version: req.strategy?.prompt_version ?? 'v2_rule_grounded',
        sample_fps: req.strategy?.sample_fps ?? 2.0,
        max_tool_steps: req.strategy?.max_tool_steps ?? 6,
        rag_top_k: req.strategy?.rag_top_k ?? 3,
      }
      const hint = (req.query_hint || clip?.title || '').trim()
      const isTravel = /走步|中枢脚|带球走/.test(hint)
      const isUnsportsmanlike = /违体|恶意|破坏/.test(hint)
      const isBlock = /阻挡|撞人/.test(hint)
      const predicted_call: T.CallCategory = isTravel
        ? 'traveling'
        : isUnsportsmanlike
          ? 'unsportsmanlike_foul'
          : isBlock
            ? 'blocking_foul'
            : 'illegal_screen'
      const labelMap: Record<string, string> = {
        traveling: '带球走违例',
        unsportsmanlike_foul: '违体犯规',
        blocking_foul: '阻挡犯规',
        illegal_screen: '非法掩护',
      }
      const primaryRule = isTravel
        ? MOCK_RULES['FIBA-25']
        : isUnsportsmanlike
          ? MOCK_RULES['FIBA-37']
          : isBlock
            ? MOCK_RULES['FIBA-33.4']
            : MOCK_RULES['FIBA-33.7']
      const cited = strategy.rag_top_k > 0 ? [primaryRule, MOCK_RULES['FIBA-33.1']].slice(0, strategy.rag_top_k) : []
      const lowSteps = strategy.max_tool_steps <= 2
      const confidence = lowSteps ? 0.48 : Math.min(0.96, Number((0.78 + strategy.sample_fps * 0.06).toFixed(2)))
      const allSteps: T.AgentTraceStep[] = [
        {
          step_index: 1,
          tool_name: 'get_whistle_acoustic_meta',
          args_summary: JSON.stringify({ event_id: req.event_id ?? clip?.whistle_event_id ?? null }),
          result_summary: `whistle=${(req.whistle_time_sec ?? end - 3).toFixed(1)}s, conf=0.93`,
          latency_ms: 4,
          estimated_tokens: 105,
          retries: 0,
          status: 'ok',
          error_code: null,
        },
        {
          step_index: 2,
          tool_name: 'sample_frames',
          args_summary: JSON.stringify({ media_id: req.media_id ?? clip?.media_id ?? 'media-1', start_sec: start, end_sec: end, fps: strategy.sample_fps }),
          result_summary: `sampled ${Math.max(4, Math.round((end - start) * strategy.sample_fps))} frames`,
          latency_ms: Math.round(10 + strategy.sample_fps * 6),
          estimated_tokens: Math.round(140 + strategy.sample_fps * 40),
          retries: 0,
          status: 'ok',
          error_code: null,
        },
        {
          step_index: 3,
          tool_name: 'zoom_contact_region',
          args_summary: JSON.stringify({ time_sec: Number(((start + end) / 2).toFixed(1)), bbox: [0.3, 0.25, 0.7, 0.8] }),
          result_summary: `contact_focus=${predicted_call}`,
          latency_ms: 14,
          estimated_tokens: 185,
          retries: 0,
          status: 'ok',
          error_code: null,
        },
        {
          step_index: 4,
          tool_name: 'search_fiba_rules',
          args_summary: JSON.stringify({ query: hint || labelMap[predicted_call], top_k: strategy.rag_top_k }),
          result_summary: cited.length ? `matched ${cited.map(r => r.rule_id).join(', ')}` : 'no rules retrieved',
          latency_ms: 8,
          estimated_tokens: 130,
          retries: 0,
          status: 'ok',
          error_code: null,
        },
      ]
      const steps = allSteps.slice(0, Math.max(1, strategy.max_tool_steps))

      const record: T.AgentAnalyzeResponse = {
        trace_id: nextId('trc_mock'),
        clip_id: req.clip_id ?? clip?.id ?? null,
        media_id: req.media_id ?? clip?.media_id ?? 'media-1',
        event_id: req.event_id ?? clip?.whistle_event_id ?? null,
        backend_mode: req.backend_mode ?? 'mock',
        strategy_id: strategy.strategy_id,
        status: lowSteps ? 'fallback' : 'completed',
        suggested_start_sec: Number((start + 0.3).toFixed(2)),
        suggested_end_sec: Number(Math.max(start + 1.0, end - 0.2).toFixed(2)),
        predicted_call,
        predicted_call_label: labelMap[predicted_call],
        confidence,
        cited_rules: cited,
        reasoning_zh: `多模态 Agent 综合声学哨声与 ${strategy.sample_fps}fps 关键帧接触区研判：倾向认定为「${labelMap[predicted_call]}」，参考 ${primaryRule.article_no}（${primaryRule.title}）。`,
        total_latency_ms: steps.reduce((s, x) => s + x.latency_ms, 0),
        estimated_tokens: steps.reduce((s, x) => s + x.estimated_tokens, 0),
        steps,
        created_at: nowIso(),
      }
      traces.unshift(record)
      return { handled: true, result: record }
    }

    if (key === 'traces' && !sub && method === 'GET') {
      const clipId = params.get('clip_id')
      const strategyId = params.get('strategy_id')
      const status = params.get('status')
      const limit = Math.max(1, Math.min(200, Number(params.get('limit') || 50)))
      const offset = Math.max(0, Number(params.get('offset') || 0))
      const filtered = traces.filter(item =>
        (!clipId || item.clip_id === clipId)
        && (!strategyId || item.strategy_id === strategyId)
        && (!status || item.status === status),
      )
      return {
        handled: true,
        result: {
          items: filtered.slice(offset, offset + limit).map(toTraceSummary),
          total: filtered.length,
        },
      }
    }

    if (key === 'traces' && sub && method === 'GET') {
      const found = traces.find(t => t.trace_id === decodeURIComponent(sub))
      if (!found) throw new ApiError(404, 'Trace 不存在')
      return { handled: true, result: found }
    }
  }

  if (resource === 'eval-harness') {
    if (key === 'run' && method === 'POST') {
      const req = body as unknown as T.EvalHarnessRunRequest
      const base = req.baseline_strategy
      const cand = req.candidate_strategy ?? null
      const baseMetrics: T.EvalMetrics = {
        mae_start_sec: Number(Math.max(0.45, 1.55 - base.sample_fps * 0.35).toFixed(2)),
        mae_end_sec: Number(Math.max(0.4, 1.25 - base.sample_fps * 0.28).toFixed(2)),
        mean_iou: Number(Math.min(0.95, 0.68 + base.sample_fps * 0.08 + (base.max_tool_steps >= 4 ? 0.03 : -0.08)).toFixed(2)),
        call_f1: Number(Math.min(0.95, 0.68 + (base.rag_top_k > 0 ? 0.08 : -0.15)).toFixed(2)),
        rule_grounding_rate: base.rag_top_k > 0 ? 0.88 : 0.25,
        avg_latency_ms: Number((26 + base.sample_fps * 10 + base.max_tool_steps * 2).toFixed(1)),
        avg_tokens: Math.round(360 + base.sample_fps * 80 + base.rag_top_k * 35),
      }
      let candMetrics: T.EvalMetrics | null = null
      let deltas: T.EvalMetrics | null = null
      let promotion: T.PromotionReport = {
        decision: 'BASELINE_ONLY',
        reason: '未提供 Candidate 策略，仅输出 Baseline 评测基线与 Badcase 归因。',
        net_improved: false,
        critical_regression_count: 0,
        regressions: [],
      }

      if (cand) {
        const degraded = cand.max_tool_steps <= 2 || cand.rag_top_k === 0 || cand.sample_fps < base.sample_fps
        candMetrics = {
          mae_start_sec: Number(Math.max(0.35, 1.55 - cand.sample_fps * 0.42 + (degraded ? 0.65 : 0)).toFixed(2)),
          mae_end_sec: Number(Math.max(0.35, 1.25 - cand.sample_fps * 0.32 + (degraded ? 0.45 : 0)).toFixed(2)),
          mean_iou: Number(Math.max(0.45, Math.min(0.96, 0.70 + cand.sample_fps * 0.09 - (degraded ? 0.14 : 0))).toFixed(2)),
          call_f1: Number(Math.max(0.4, Math.min(0.96, 0.72 + (cand.rag_top_k >= 3 ? 0.16 : 0.04) - (degraded ? 0.18 : 0))).toFixed(2)),
          rule_grounding_rate: cand.rag_top_k === 0 ? 0.0 : cand.rag_top_k >= 3 ? 1.0 : 0.88,
          avg_latency_ms: Number((26 + cand.sample_fps * 10 + cand.max_tool_steps * 2).toFixed(1)),
          avg_tokens: Math.round(360 + cand.sample_fps * 80 + cand.rag_top_k * 35),
        }
        deltas = {
          mae_start_sec: Number((candMetrics.mae_start_sec - baseMetrics.mae_start_sec).toFixed(2)),
          mae_end_sec: Number((candMetrics.mae_end_sec - baseMetrics.mae_end_sec).toFixed(2)),
          mean_iou: Number((candMetrics.mean_iou - baseMetrics.mean_iou).toFixed(2)),
          call_f1: Number((candMetrics.call_f1 - baseMetrics.call_f1).toFixed(2)),
          rule_grounding_rate: Number((candMetrics.rule_grounding_rate - baseMetrics.rule_grounding_rate).toFixed(2)),
          avg_latency_ms: Number((candMetrics.avg_latency_ms - baseMetrics.avg_latency_ms).toFixed(1)),
          avg_tokens: candMetrics.avg_tokens - baseMetrics.avg_tokens,
        }
        const regressions: T.EvalRegressionItem[] = degraded
          ? [{
            sample_id: 's_01',
            is_critical: true,
            metric: cand.rag_top_k === 0 ? 'rule_grounding_rate' : 'mean_iou',
            baseline_value: baseMetrics.mean_iou,
            candidate_value: candMetrics.mean_iou,
            delta: deltas.mean_iou,
            reason: cand.rag_top_k === 0
              ? '关键回归样本规则引用丢失（rule_hallucination）'
              : '关键回归样本时间区间 IoU 退化超过 0.05 门限',
          }]
          : []
        const netImproved = deltas.mean_iou >= (req.gate_config?.min_iou_delta ?? 0.01)
          && deltas.call_f1 >= (req.gate_config?.min_call_f1_delta ?? 0)
          && deltas.rule_grounding_rate >= (req.gate_config?.min_rule_grounding_delta ?? 0)
        const promoted = netImproved && regressions.length <= (req.gate_config?.max_critical_regressions ?? 0)
        promotion = {
          decision: promoted ? 'PROMOTED' : 'REJECTED',
          reason: promoted
            ? `全量核心指标净提升（IoU ${deltas.mean_iou >= 0 ? '+' : ''}${deltas.mean_iou}），关键回归子集零退化，准予晋级。`
            : regressions.length
              ? `触发防退化门禁拦截：检测到 ${regressions.length} 条关键回归样本退化。`
              : '未达到核心指标净提升门限，拦截晋级。',
          net_improved: netImproved,
          critical_regression_count: regressions.length,
          regressions,
        }
      }

      const detail: T.EvalHarnessRunDetail = {
        run_id: nextId('eval_mock'),
        run_name: req.run_name?.trim() || `策略自进化评测 #${runs.length + 1}`,
        dataset_source: req.dataset_source ?? 'builtin',
        sample_count: 8,
        backend_mode: req.backend_mode ?? 'mock',
        baseline_strategy: base,
        candidate_strategy: cand,
        baseline_metrics: baseMetrics,
        candidate_metrics: candMetrics,
        metric_deltas: deltas,
        promotion,
        badcase_summary: seedRuns()[0].badcase_summary,
        badcases: seedRuns()[0].badcases,
        created_at: nowIso(),
      }
      runs.unshift(detail)
      return { handled: true, result: detail }
    }

    if (key === 'runs' && !sub && method === 'GET') {
      const limit = Math.max(1, Math.min(200, Number(params.get('limit') || 50)))
      const offset = Math.max(0, Number(params.get('offset') || 0))
      return {
        handled: true,
        result: {
          items: runs.slice(offset, offset + limit).map(toRunSummary),
          total: runs.length,
        },
      }
    }

    if (key === 'runs' && sub && method === 'GET') {
      const found = runs.find(r => r.run_id === decodeURIComponent(sub))
      if (!found) throw new ApiError(404, '评测记录不存在')
      return { handled: true, result: found }
    }
  }

  return { handled: false }
}
