import { timeLabel } from './ui'

const states = {
  team_a: ['A 队控球', '#2563eb'], team_b: ['B 队控球', '#ea580c'],
  contested: ['争抢', '#9333ea'], no_ball: ['未见球', '#64748b'], free_ball: ['球无人控制', '#059669'],
} as const
const reasons: Record<string, string> = {
  insufficient_control_evidence: '控球证据不足', window_start: '证据窗口起点',
  opponent_control: '此前由对方控球', dead_gap: '控球中断时间过长',
  pass_gap: '传球间隔超过阈值', uncertain_gap: '中间存在归属不明的控球',
  legacy_single_player: '单球员控球规则', mock_team_control: '模拟同队控球',
}

type Segment = { start_sec: number; end_sec: number; state: keyof typeof states }

function isSegment(value: unknown): value is Segment {
  if (typeof value !== 'object' || !value) return false
  const item = value as Partial<Segment>
  return typeof item.start_sec === 'number' && Number.isFinite(item.start_sec) &&
    typeof item.end_sec === 'number' && Number.isFinite(item.end_sec) && item.end_sec > item.start_sec &&
    typeof item.state === 'string' && Object.hasOwn(states, item.state)
}

export default function TeamTimeline({ evidence }: { evidence?: Record<string, unknown> }) {
  const raw = evidence?.team_timeline
  const segments = Array.isArray(raw) ? raw.filter(isSegment) : []
  if (!segments.length) return null
  const start = Math.min(...segments.map(segment => segment.start_sec))
  const end = Math.max(...segments.map(segment => segment.end_sec))
  const percent = (time: number) => 100 * (time - start) / (end - start)
  const team = evidence?.attacking_team === 'team_a' ? 'A 队' : evidence?.attacking_team === 'team_b' ? 'B 队' : '未确定'
  const reason = typeof evidence?.boundary_reason === 'string' ? evidence.boundary_reason : '未提供'
  return <section className="panel mt-4" aria-label="回合控球证据">
    <strong>回合控球证据</strong>
    <p className="muted">进攻方：{team} · 边界依据：{reasons[reason] ?? reason}</p>
    <div className="team-track relative h-3 rounded">
      {segments.map(({ start_sec, end_sec, state }, index) => {
        const label = `${states[state][0]} ${timeLabel(start_sec)} – ${timeLabel(end_sec)}`
        return <span key={index} role="img" aria-label={label} title={label} className="absolute h-full"
          style={{ left: `${percent(start_sec)}%`, width: `${percent(end_sec) - percent(start_sec)}%`, backgroundColor: states[state][1] }} />
      })}
    </div>
    <div className="timeline-ruler"><span>{timeLabel(start)}</span><span>{timeLabel(end)}</span></div>
    <div className="flex flex-wrap gap-2">{Object.values(states).map(([label, color]) =>
      <span className="badge" key={label}><span aria-hidden="true" style={{ color }}>● </span>{label}</span>)}</div>
  </section>
}
