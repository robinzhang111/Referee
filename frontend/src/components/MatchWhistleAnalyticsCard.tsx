import { AlertTriangle, BarChart3 } from 'lucide-react'
import { whistleTypeLabels, type ClipOut, type MatchWhistleAnalyticsOut, type WhistleType } from '../types/api'
import { Empty, WhistleTypeBadge, timeLabel } from './ui'

interface Props {
  analytics: MatchWhistleAnalyticsOut | null
  clips: ClipOut[]
  activePeriod?: string
  activeWhistleType?: WhistleType | ''
  onSelectPeriod?: (period: string) => void
  onSelectWhistleType?: (type: WhistleType) => void
  onOpenClip?: (clip: ClipOut) => void
}

const pct = (ratio: number) => `${Math.round(ratio * 100)}%`

export default function MatchWhistleAnalyticsCard({ analytics, clips, activePeriod, activeWhistleType, onSelectPeriod, onSelectWhistleType, onOpenClip }: Props) {
  if (!analytics) return null
  const { total_whistles, no_call_count, by_period, by_whistle_type, by_call_result, by_referee_position, no_call_items } = analytics
  const maxPeriodTotal = Math.max(1, ...by_period.map(item => item.total))
  const clipById = new Map(clips.map(clip => [clip.id, clip]))

  return (
    <section className="panel mt-6" aria-label="本场鸣哨与执裁数据">
      <div className="section-heading">
        <div>
          <h2><BarChart3 size={18} />本场鸣哨与执裁数据</h2>
          <p className="muted">自动统计每节鸣哨次数、短/长/双哨分布、各位置裁判吹哨及漏哨清单（已自动排除误报）。</p>
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="按哨音类型筛选本场片段">
          {(['short', 'long', 'double', 'no_call'] as WhistleType[]).map(wt => (
            <button key={wt} type="button"
              className={`analytics-type-chip ${activeWhistleType === wt ? 'active' : ''}`}
              aria-pressed={activeWhistleType === wt}
              onClick={() => onSelectWhistleType?.(wt)}>
              {whistleTypeLabels[wt]}
            </button>
          ))}
        </div>
      </div>

      <div className="analytics-kpi-grid">
        <div className="analytics-kpi">
          <span>总鸣哨数</span>
          <strong>{total_whistles}</strong>
        </div>
        <div className="analytics-kpi">
          <span>短哨 (&lt;0.6s)</span>
          <strong>{by_whistle_type.short} <small className="muted">{pct(by_whistle_type.short_ratio)}</small></strong>
        </div>
        <div className="analytics-kpi">
          <span>长哨 / 双哨</span>
          <strong>{by_whistle_type.long} / {by_whistle_type.double} <small className="muted">{pct(by_whistle_type.long_ratio)} / {pct(by_whistle_type.double_ratio)}</small></strong>
        </div>
        <div className="analytics-kpi">
          <span>标记漏哨 (No-call)</span>
          <strong>{no_call_count}</strong>
        </div>
      </div>

      <div className="analytics-columns">
        <div>
          <h3 className="!mt-0">分节鸣哨柱状图（Q1–Q4 / OT）</h3>
          {by_period.length > 0 ? (
            <div>
              {by_period.map(item => {
                const widthPct = item.total > 0 ? Math.max(6, (item.total / maxPeriodTotal) * 100) : 0
                const shortW = item.total > 0 ? (item.short / item.total) * widthPct : 0
                const longW = item.total > 0 ? (item.long / item.total) * widthPct : 0
                const doubleW = item.total > 0 ? (item.double / item.total) * widthPct : 0
                return (
                  <button type="button" key={item.period}
                    className={`analytics-filter-btn ${activePeriod === item.period ? 'active' : ''}`}
                    aria-pressed={activePeriod === item.period}
                    title={`点击筛选 ${item.period} 片段`}
                    onClick={() => onSelectPeriod?.(item.period)}>
                    <div className="period-bar-row !mb-0">
                      <strong className="text-sm">{item.period}</strong>
                      <div className="period-bar-track" aria-label={`${item.period} 共 ${item.total} 声哨`}>
                        {shortW > 0 && <div className="period-bar-seg-short" style={{ width: `${shortW}%` }} title={`短哨 ${item.short}`} />}
                        {longW > 0 && <div className="period-bar-seg-long" style={{ width: `${longW}%` }} title={`长哨 ${item.long}`} />}
                        {doubleW > 0 && <div className="period-bar-seg-double" style={{ width: `${doubleW}%` }} title={`双哨 ${item.double}`} />}
                      </div>
                      <span className="muted text-xs whitespace-nowrap">
                        {item.total} 声（短{item.short}/长{item.long}/双{item.double}）
                        {item.no_call > 0 && <strong className="ml-1 text-[var(--alert-ink)]">漏哨 {item.no_call}</strong>}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          ) : (
            <Empty>暂无分节鸣哨数据。在截片工作台识别哨声或标记 Q1–Q4 分界点后即可展示。</Empty>
          )}
        </div>

        <div>
          <h3 className="!mt-0">执裁位置与判罚结论</h3>
          <div className="flex flex-wrap gap-2 mb-3">
            {by_referee_position.map(pos => (
              <span key={pos.role} className="badge">
                {pos.role}{pos.referee_name ? ` ${pos.referee_name}` : ''}：{pos.count}
              </span>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <span className="badge">判罚正确：{by_call_result.correct}</span>
            <span className="badge">漏判：{by_call_result.missed}</span>
            <span className="badge">错判：{by_call_result.incorrect}</span>
            <span className="badge">待讨论：{by_call_result.discuss}</span>
            <span className="badge">未判定：{by_call_result.unset}</span>
          </div>
        </div>
      </div>

      <div className="mt-4 pt-3 border-t border-[var(--line)]">
        <h3 className="!mt-0 flex items-center gap-1.5">
          <AlertTriangle size={15} className="text-[var(--alert-ink)]" />
          漏哨（No-call）清单 <span className="count">{no_call_items.length}</span>
        </h3>
        {no_call_items.length > 0 ? (
          <div className="clip-list">
            {no_call_items.map(item => {
              const linkedClip = item.clip_id ? clipById.get(item.clip_id) : undefined
              return (
                <div className="clip-row" key={item.event_id}>
                  <div className="grow min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <WhistleTypeBadge type="no_call" />
                      <span className="badge">{item.period}</span>
                      <strong>{item.title}</strong>
                      <span className="muted text-xs">{timeLabel(item.time_sec)} · {item.media_name}</span>
                    </div>
                    {item.summary && item.summary !== item.title && <p className="muted mt-1">{item.summary}</p>}
                  </div>
                  {linkedClip && onOpenClip && (
                    <button type="button" onClick={() => onOpenClip(linkedClip)}>打开复盘</button>
                  )}
                </div>
              )
            })}
          </div>
        ) : (
          <p className="muted">本场暂无标记漏哨。在截片工作台按快捷键 <kbd>N</kbd> 可一键标记并截片。</p>
        )}
      </div>
    </section>
  )
}
