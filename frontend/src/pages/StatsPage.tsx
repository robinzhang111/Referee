import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { Alert, Empty, Loading, PageHeading, useResource } from '../components/ui'
import { callLabels, sourceLabels, type CallBreakdown, type MonthlyActivity, type RefereeStatsOut,
  type StatsDateRange, type StatsFilters, type StatsOverviewOut, type StatsTag } from '../types/api'

const colors = ['#087f91', '#bb7030', '#bd3346', '#735bc2', '#798da5']
const percent = (ratio: number) => `${Number((ratio * 100).toFixed(2))}%`

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="panel"><h2 className="mb-4">{title}</h2>{children}</section>
}

function Metric({ label, children, detail }: { label: string; children: ReactNode; detail?: ReactNode }) {
  return <div className="stat"><span>{label}</span><strong>{children}</strong>{detail}</div>
}

function Distribution({ rows, donut = false }: { rows: [string, number][]; donut?: boolean }) {
  const total = rows.reduce((sum, [, count]) => sum + count, 0)
  let leading = 0
  const segments = rows.map(([label, count], index) => {
    const width = total ? 100 * count / total : 0
    const start = leading
    leading += width
    return { label, count, start, width, color: colors[index] }
  })
  return <>
    <svg className="stats-bar-track h-3 w-full overflow-hidden rounded-full" viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden="true">
      {segments.map(({ label, start, width, color }) => <rect key={label} x={start} width={width} height="12" fill={color} />)}
    </svg>
    <div className="mt-4 flex flex-wrap items-center gap-4">
      {donut && <svg aria-hidden="true" viewBox="0 0 100 100" className="mx-auto size-24 shrink-0">
        <g fill="none" strokeWidth="14" transform="rotate(-90 50 50)">
          <circle cx="50" cy="50" r="39" stroke="var(--track-bg)" />
          {segments.filter(segment => segment.count).map(({ label, start, width, color }) =>
            <circle key={label} cx="50" cy="50" r="39" pathLength="100" stroke={color}
              strokeDasharray={`${width} ${100 - width}`} strokeDashoffset={-start} />)}
        </g>
        <text x="50" y="50" dominantBaseline="central" textAnchor="middle" className="fill-current text-lg font-semibold">{total}</text>
      </svg>}
      <ul className={`grid min-w-44 flex-1 gap-2 text-sm ${donut ? '' : 'sm:grid-cols-2'}`}>
        {segments.map(({ label, count, color }) => <li key={label} className="stats-legend-item flex items-center justify-between gap-2 rounded-md px-2.5 py-1.5">
          <span className="flex items-center gap-2"><span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />{label}</span>
          <span className="shrink-0 tabular-nums"><b>{count}</b> <span className="muted">· {percent(total ? count / total : 0)}</span></span>
        </li>)}
      </ul>
    </div>
  </>
}

function Calls({ breakdown }: { breakdown: CallBreakdown }) {
  const order = ['correct', 'missed', 'incorrect', 'discuss', 'unset'] as const
  return <Panel title="判罚结论"><Distribution rows={order.map(key => [callLabels[key === 'unset' ? '' : key], breakdown[key]])} donut /></Panel>
}

function TagRanking({ tags }: { tags: StatsTag[] }) {
  return <Panel title="高频犯规与违例 · Top 10">
    {tags.length ? <ol className="grid gap-1.5">{tags.map(tag =>
      <li key={tag.tag_id}>
        <Link className="stats-rank-link grid grid-cols-[minmax(5rem,1fr)_minmax(2rem,2fr)_auto] items-center gap-3 rounded-md px-2 py-1.5 text-sm"
          to={`/reviews?${new URLSearchParams({ tag_id: tag.tag_id })}`}>
          <span>{tag.name} <span className="muted">{tag.group_name}</span></span>
          <svg aria-hidden="true" viewBox="0 0 100 8" preserveAspectRatio="none" className="stats-bar-track h-2 w-full overflow-hidden rounded-full">
            <rect width={100 * tag.count / tags[0].count} height="8" fill={tag.group_name === '犯规' ? colors[0] : colors[3]} />
          </svg>
          <b className="tabular-nums">{tag.count}<span className="sr-only"> 个片段</span></b>
        </Link>
      </li>)}</ol> : <Empty>暂无犯规或违例标签</Empty>}
  </Panel>
}

function Activity({ months }: { months: MonthlyActivity[] }) {
  const max = months.reduce((largest, month) => Math.max(largest, month.match_count, month.clip_count), 1)
  return <Panel title="月度执裁活跃趋势">
    {months.length ? <>
      <div className="mb-4 flex flex-wrap gap-4 text-sm">
        <span className="teal">■ 比赛场次</span><span className="text-[#735bc2]">■ 片段数</span>
      </div>
      <div className="flex gap-3 overflow-x-auto pb-2">
        {months.map(month => <div key={month.month} className="min-w-20 flex-1 text-center">
          <svg role="img" aria-label={`${month.month}，${month.match_count} 场比赛，${month.clip_count} 个片段`}
            viewBox="0 0 60 105" className="mx-auto h-28 w-16">
            {[month.match_count, month.clip_count].map((count, index) => {
              const height = 100 * count / max
              return <rect key={index} x={8 + index * 25} y={100 - height} width="18" height={height} rx="2" fill={colors[index ? 3 : 0]} />
            })}
            <path d="M0 100H60" stroke="var(--line-strong)" />
          </svg>
          <div className="text-xs tabular-nums">{month.month}</div>
          <div className="muted">{month.match_count} 场 / {month.clip_count} 段</div>
        </div>)}
      </div>
    </> : <Empty>暂无月度记录</Empty>}
  </Panel>
}

function Overview({ stats }: { stats: StatsOverviewOut }) {
  const { match_count, format_breakdown, clip_count, reviewed_clip_count, review_completion_rate } = stats
  return <div className="grid gap-4">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Metric label="总比赛数" detail={<>
        <p className="muted">5v5 {format_breakdown['5v5']} 场 · 3v3 {format_breakdown['3v3']} 场</p>
        <p className="muted">5v5 {percent(match_count ? format_breakdown['5v5'] / match_count : 0)} · 3v3 {percent(match_count ? format_breakdown['3v3'] / match_count : 0)}</p>
      </>}>{match_count}</Metric>
      <Metric label="总片段数">{clip_count}</Metric>
      <Metric label="复盘完成率" detail={<><progress aria-label="复盘完成率" max={1} value={review_completion_rate} className="h-2 w-full accent-[#087f91]" />
        <p className="muted">{reviewed_clip_count} / {clip_count} 个片段已复盘</p></>}>{percent(review_completion_rate)}</Metric>
      <Metric label="疑难标星数">{stats.flagged_clip_count}</Metric>
    </div>
    <div className="grid gap-4 lg:grid-cols-2">
      <Calls breakdown={stats.call_result_breakdown} />
      <Panel title="片段起点来源"><Distribution rows={(['ai_possession', 'fallback', 'manual'] as const).map(key => [sourceLabels[key], stats.start_source_breakdown[key]])} /></Panel>
      <TagRanking tags={stats.top_tags} /><Activity months={stats.monthly_activity} />
    </div>
  </div>
}

function Personal({ stats }: { stats: RefereeStatsOut }) {
  return <div className="grid gap-4">
    <div className="flex flex-wrap items-center gap-2"><h2>{stats.referee.name}</h2>
      {stats.referee.level && <span className="badge">{stats.referee.level}</span>}
    </div>
    <div className="grid gap-3 sm:grid-cols-3">
      <Metric label="执裁场次">{stats.match_count}</Metric>
      <Metric label="吹罚片段">{stats.whistle_clip_count}</Metric>
      <Metric label="已复盘吹罚片段">{stats.reviewed_whistle_clip_count}</Metric>
    </div>
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="执裁岗位"><Distribution rows={(['CC', 'U1', 'U2'] as const).map(role => [role, stats.role_breakdown[role]])} /></Panel>
      <Calls breakdown={stats.call_result_breakdown} />
      <TagRanking tags={stats.top_tags} />
      <Panel title="近期执裁比赛">{stats.recent_matches.length ? <ul className="divide-y divide-slate-100">
        {stats.recent_matches.map(match => <li key={`${match.match_id}-${match.role}`} className="py-2">
          <Link to={`/matches/${encodeURIComponent(match.match_id)}`}>{match.home_team} vs {match.away_team}</Link>
          <div className="muted">{match.match_date} · {match.event_name || '赛事未填写'} · {match.role} · {match.clip_count} 个片段</div>
        </li>)}
      </ul> : <Empty>该时间范围内暂无执裁比赛</Empty>}</Panel>
    </div>
  </div>
}

function StatsResult({ refereeId, filters }: { refereeId: string; filters: StatsFilters }) {
  const stats = useResource<StatsOverviewOut | RefereeStatsOut>(() => {
    const { date_from, date_to } = filters
    return refereeId ? api.refereeStats(refereeId, { date_from, date_to }) : api.statsOverview(filters)
  })
  if (stats.loading) return <Loading />
  if (stats.error) return <Alert message={stats.error} retry={stats.reload} />
  if (!stats.data) return null
  return 'referee' in stats.data ? <Personal stats={stats.data} /> : <Overview stats={stats.data} />
}

export default function StatsPage() {
  const [params, setParams] = useSearchParams()
  const refereeId = params.get('referee_id') ?? ''
  const referees = useResource(() => api.referees())
  const [dates, setDates] = useState<StatsDateRange>({})
  const [format, setFormat] = useState<StatsFilters['match_format']>('')
  const filters = { ...dates, match_format: refereeId ? undefined : format }
  const reversed = dates.date_from && dates.date_to && dates.date_from > dates.date_to
  return <>
    <PageHeading eyebrow="STATISTICS" title="统计看板" description="查看全库复盘进度、判罚分布与裁判员执裁记录。" />
    <div className="panel mb-4 grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <label>统计视角<select value={refereeId} onChange={event => setParams(event.target.value ? { referee_id: event.target.value } : {})}>
        <option value="">全库概览</option>
        {refereeId && !referees.data?.items.some(ref => ref.id === refereeId) && <option value={refereeId}>所选裁判员</option>}
        {referees.data?.items.map(ref => <option key={ref.id} value={ref.id}>{ref.name}</option>)}
      </select></label>
      <label>开始日期<input type="date" value={dates.date_from ?? ''} onChange={event => setDates({ ...dates, date_from: event.target.value })} /></label>
      <label>结束日期<input type="date" value={dates.date_to ?? ''} onChange={event => setDates({ ...dates, date_to: event.target.value })} /></label>
      {!refereeId && <label>赛制<select value={format} onChange={event => setFormat(event.target.value as StatsFilters['match_format'])}>
        <option value="">全部赛制</option><option value="5v5">5v5</option><option value="3v3">3v3</option>
      </select></label>}
    </div>
    <Alert message={referees.error} retry={referees.reload} />
    {reversed ? <Alert message="开始日期不能晚于结束日期" />
      : <StatsResult key={JSON.stringify([refereeId, filters])} refereeId={refereeId} filters={filters} />}
  </>
}
