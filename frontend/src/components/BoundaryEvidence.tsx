import type { EndSource, StartSource, WhistleEventOut } from '../types/api'

const startLabels: Record<StartSource, string> = { ai_possession: 'AI 识别球权起点', fallback: '默认提前截取', manual: '手动调整' }
const endLabels: Record<EndSource, string> = { ai_reporting: 'AI 识别报告结束', vlm_reporting: 'AI 语义定位终点', fallback: '默认延后截取', manual: '手动调整' }
const reasonLabels: Record<string, string> = {
  fallback_window: '未检出明显球权转换，按默认提前秒数截取',
  fallback_end_window: '未检出明确结束手势，按默认延后秒数截取',
  video_reporting_end: '记录台区域运动结束',
  onnx_reporting_end: '裁判放下手臂并离开记录台方向',
  video_motion_start: '根据画面运动变化定位回合起点',
}

export default function BoundaryEvidence({ event }: { event: WhistleEventOut }) {
  const end = event.end_source ?? 'fallback'
  return <div>
    <div className="flex flex-wrap gap-1">
      <span className={`badge source-${event.start_source}`}>起点 · {startLabels[event.start_source]}</span>
      <span className={`badge source-${end === 'fallback' || end === 'manual' ? end : 'ai_possession'}`}>终点 · {endLabels[end]}</span>
    </div>
    {(['possession_reason', 'reporting_end_reason'] as const).map((key, index) => {
      const reason = event.evidence?.[key]
      return typeof reason === 'string' && reason.trim() && <p key={key} className="muted break-words">{index ? '终点依据' : '起点依据'} · {reasonLabels[reason] ?? reason}</p>
    })}
  </div>
}
