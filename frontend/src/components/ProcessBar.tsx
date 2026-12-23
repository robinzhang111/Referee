import { useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronUp } from 'lucide-react'

export interface ProcessStep {
  title: string
  detail: string
}

export interface ProcessSummary {
  label: string
  eventsCount: number
  clipsCount?: number
  elapsedMs?: number
  steps: ProcessStep[]
}

function formatElapsed(ms?: number) {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return ''
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`
}

export default function ProcessBar({ summary }: { summary: ProcessSummary }) {
  const [open, setOpen] = useState(false)
  const elapsed = formatElapsed(summary.elapsedMs)
  return (
    <div className={`process-bar ${open ? 'expanded' : ''}`} role="status" aria-label="AI 处理过程摘要">
      <button type="button" className="process-bar-summary" aria-expanded={open} onClick={() => setOpen(value => !value)}>
        <span className="process-bar-left">
          <CheckCircle2 size={15} className="process-bar-check" aria-hidden="true" />
          <strong>{summary.label}</strong>
          <span className="muted">
            · 命中 {summary.eventsCount} 声哨声
            {summary.clipsCount !== undefined ? ` · 生成 ${summary.clipsCount} 个片段` : ''}
            {elapsed ? ` · 耗时 ${elapsed}` : ''}
          </span>
        </span>
        <span className="process-bar-toggle">
          {open ? <>收起<ChevronUp size={14} /></> : <>详情<ChevronDown size={14} /></>}
        </span>
      </button>
      {open && (
        <div className="process-bar-steps">
          {summary.steps.map((step, index) => (
            <div className="process-step-line" key={`${step.title}-${index}`}>
              <span className="process-step-dot" aria-hidden="true" />
              <div className="process-step-content">
                <span className="process-step-title">{step.title}</span>
                <span className="process-step-detail">{step.detail}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
