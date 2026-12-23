import { useEffect, useEffectEvent, useState } from 'react'
import { Link } from 'react-router-dom'
import { subscribeRun } from '../api'
import type { RunProgress } from '../types/api'

const labels = {
  queued: '等待处理', running: '正在处理', whistle: '找哨声', possession: '找进攻起点',
  clipping: '自动截片', completed: '自动处理完成', failed: '自动处理失败',
}

export default function AutoPipelineProgress({ runId, name, workbench, onSettled }: {
  runId: string; name: string; workbench: string; onSettled: () => void
}) {
  const [value, setValue] = useState<RunProgress>({ status: 'queued', progress: 0, message: '', events_count: 0 })
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const settled = useEffectEvent(onSettled)
  useEffect(() => subscribeRun(runId, next => {
    setValue(next)
    if (next.status === 'completed' || next.status === 'failed') settled()
  }, setError), [runId, retry])
  const terminal = value.status === 'completed' || value.status === 'failed'
  const missing = value.events_count - (value.clips_count ?? 0)
  return <div className="run-progress" role="status" aria-label={`自动处理 ${name}`}>
    <strong>{name}</strong>
    <span>找哨声 → 找进攻起点 → 自动截片</span>
    <span>{labels[value.phase ?? value.status]} · {Math.round(value.progress * 100)}% · 已生成 {value.clips_count ?? 0} 个片段
      {value.phase === 'clipping' && value.message.startsWith('clipping ') && ` · 已处理 ${value.message.slice(9)}`}
    </span>
    <progress max={1} value={value.progress} aria-label="自动处理进度" />
    {value.status === 'completed' && value.clips_count !== undefined && missing > 0 && <span>{missing} 个事件未生成片段，可进入工作台检查。</span>}
    {value.status === 'failed' && <span>{value.message}</span>}
    {terminal && <Link to={workbench}>去时间轴微调</Link>}
    {error && <span>{error} <button onClick={() => { setError(''); setRetry(n => n + 1) }}>重连进度</button></span>}
  </div>
}
