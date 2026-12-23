import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, Search, Trash2, CalendarDays, Film, X } from 'lucide-react'
import { api } from '../api'
import type { MatchSummary } from '../types/api'
import MatchFormModal from '../components/MatchFormModal'
import { Alert, ConfirmDialog, Empty, Loading, PageHeading, useAction, useResource } from '../components/ui'

const GUIDE_DISMISSED_KEY = 'referee_review_guide_dismissed'
function readGuideDismissed() {
  try { return window.localStorage.getItem(GUIDE_DISMISSED_KEY) === '1' } catch { return false }
}

export default function MatchesPage() {
  const [q, setQ] = useState(''), [format, setFormat] = useState(''), [date, setDate] = useState(''), [formOpen, setFormOpen] = useState(false), [deleting, setDeleting] = useState<MatchSummary>()
  const [guideDismissed, setGuideDismissed] = useState(readGuideDismissed)
  const resource = useResource(() => api.matches({ q, match_format: format, match_date: date }), [q, format, date]), action = useAction()
  const matches = resource.data?.items ?? []
  const dismissGuide = () => {
    setGuideDismissed(true)
    try { window.localStorage.setItem(GUIDE_DISMISSED_KEY, '1') } catch { /* ignore */ }
  }
  return <>
    <PageHeading eyebrow="MATCH ARCHIVE" title="比赛档案" description="整理每一场临场记录，串联素材、判罚与复盘。" actions={<button className="primary" onClick={() => setFormOpen(true)}><Plus size={18} />新建比赛</button>} />
    {!guideDismissed && <section className="onboarding-strip" aria-label="三步快速上手引导">
      <div className="onboarding-steps">
        <span className="onboarding-step"><span className="onboarding-num">1</span>新建比赛并上传录像</span>
        <span className="onboarding-step"><span className="onboarding-num">2</span>工作台定向搜哨与截片</span>
        <span className="onboarding-step"><span className="onboarding-num">3</span>复盘标注并导出报告 / 教学包</span>
      </div>
      <button type="button" onClick={dismissGuide}><X size={14} />知道了，不再提示</button>
    </section>}
    <div className="stats-grid"><div className="stat"><span>当前筛选比赛</span><strong>{resource.data?.total ?? '—'}<small>场</small></strong></div><div className="stat"><span>复盘片段</span><strong>{matches.reduce((sum, m) => sum + m.clip_count, 0)}<small>条</small></strong></div><div className="stat"><span>已完成复盘</span><strong className="teal">{matches.reduce((sum, m) => sum + m.reviewed_clip_count, 0)}<small>条</small></strong></div></div>
    <div className="filter-bar"><label className="search-field"><Search size={18} /><input aria-label="搜索比赛" placeholder="搜索赛事、球队或场次…" value={q} onChange={e => setQ(e.target.value)} /></label><label>赛制<select value={format} onChange={e => setFormat(e.target.value)}><option value="">全部赛制</option><option value="5v5">5v5</option><option value="3v3">3v3</option></select></label><label>日期<input type="date" value={date} onChange={e => setDate(e.target.value)} /></label><button onClick={() => { setQ(''); setFormat(''); setDate('') }}>重置</button></div>
    <Alert message={resource.error} retry={resource.reload} /><Alert message={action.error} />
    {resource.loading ? <Loading /> : matches.length ? <div className="match-grid">{matches.map(match => <article className="match-card" key={match.id}>
      <div className="card-top"><span className="badge">{match.match_format}</span><span className="muted">{match.game_number} · {match.group_name}</span><button className="icon-button delete-match" aria-label={`删除比赛 ${match.home_team} 对 ${match.away_team}`} onClick={() => setDeleting(match)}><Trash2 size={16} /></button></div>
      <p className="event-name">{match.event_name}</p><Link className="match-versus" to={`/matches/${match.id}`}><span>{match.home_team}</span><strong>{match.score || 'VS'}</strong><span>{match.away_team}</span></Link>
      <div className="match-meta"><span><CalendarDays size={15} />{match.match_date} {match.match_time}</span><span>{Object.entries(match.officials).map(([role, ref]) => `${role} ${ref?.name}`).join(' / ') || '执裁组待补充'}</span></div>
      <div className="card-bottom">
        <span><Film size={15} />{match.media_count} 份素材 · {match.clip_count} 个片段</span>
        <div className="card-bottom-actions">
          <Link to={`/workbench?match_id=${match.id}`}>去截片</Link>
          {match.clip_count > 0 && <Link to={`/reviews?match_id=${match.id}`}>去复盘</Link>}
          <Link to={`/matches/${match.id}`}>查看档案</Link>
        </div>
      </div>
    </article>)}</div> : !resource.error && <Empty>暂无符合条件的比赛。可新建比赛或调整筛选。</Empty>}
    {formOpen && <MatchFormModal onClose={() => setFormOpen(false)} onSaved={() => { setFormOpen(false); resource.reload() }} />}
    {deleting && <ConfirmDialog title="删除比赛" description={`确认删除「${deleting.home_team} 对 ${deleting.away_team}」及关联资料记录？此操作无法撤销。`} busy={action.busy} error={action.error} onCancel={() => setDeleting(undefined)} onConfirm={() => void action.run(async () => { await api.deleteMatch(deleting.id); setDeleting(undefined); resource.reload() })} />}
  </>
}
