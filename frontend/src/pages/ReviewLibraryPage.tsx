import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download, FileText, Play, Search, Star } from 'lucide-react'
import { api, clipDownloadURL, exportReportURL, exportReviews, exportReviewPackage, isMockMode } from '../api'
import { callLabels, reviewLabels, sourceLabels, type ClipOut, type SearchFilters } from '../types/api'
import ReviewBatchToolbar from '../components/ReviewBatchToolbar'
import ReviewDrawer from '../components/ReviewDrawer'
import ClipThumbnail from '../components/ClipThumbnail'
import ReviewShortcuts, { isReviewInput } from '../components/ReviewShortcuts'
import { Alert, Empty, Loading, PageHeading, SourceBadge, timeLabel, useAction, useResource } from '../components/ui'

export default function ReviewLibraryPage() {
  const [searchParams] = useSearchParams()
  const [filters, setFilters] = useState<SearchFilters>(() => ({ page: 1, page_size: 12, ...(searchParams.get('match_id') ? { match_id: searchParams.get('match_id')! } : {}) }))
  const [selected, setSelected] = useState<ClipOut>()
  const [checked, setChecked] = useState<string[]>([])
  const [batchNotice, setBatchNotice] = useState('')
  const options = useResource(async () => {
    const [matches, referees, tags, stats] = await Promise.all([
      api.matches(), api.referees(), api.tags(), api.statsOverview().catch(() => null),
    ])
    return { matches: matches.items, referees: referees.items, tags: tags.groups, stats }
  })
  const results = useResource(() => api.search(filters), [JSON.stringify(filters)]), action = useAction()
  const items = results.data?.items ?? [], selectedIndex = items.findIndex(item => item.clip.id === selected?.id)
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if (selected || results.loading || event.defaultPrevented || event.repeat || event.isComposing || event.ctrlKey || event.altKey || event.metaKey || isReviewInput(event.target) || document.querySelector('dialog[open]')) return
      const key = event.key.toLowerCase()
      if (!['j', 'arrowdown', 'k', 'arrowup'].includes(key) || !items.length) return
      event.preventDefault(); setSelected(items[key === 'j' || key === 'arrowdown' ? 0 : items.length - 1].clip)
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  }, [selected, results.loading, results.data])
  const pageIds = items.map(item => item.clip.id)
  const checkedIds = checked.filter(id => pageIds.includes(id))
  const allChecked = pageIds.length > 0 && checkedIds.length === pageIds.length
  function filter<K extends keyof SearchFilters>(key: K, value: SearchFilters[K]) { setChecked([]); setBatchNotice(''); setFilters(current => ({ ...current, [key]: value, ...(key === 'page' ? {} : { page: 1 }), ...(key === 'group_name' ? { tag_id: '' } : {}) })) }
  const tags = options.data?.tags.filter(group => !filters.group_name || group.group_name === filters.group_name).flatMap(g => g.tags) ?? []
  const rawStats = options.data?.stats
  const stats = rawStats && typeof rawStats.clip_count === 'number' && rawStats.call_result_breakdown ? rawStats : null
  const unreviewedCount = stats ? Math.max(0, stats.clip_count - stats.reviewed_clip_count - stats.flagged_clip_count) : 0
  const hasAnyFilter = Boolean(filters.q || filters.match_id || filters.referee_id || filters.group_name || filters.tag_id || filters.review_status || filters.call_result || filters.start_source)
  return <><PageHeading eyebrow="REVIEW LIBRARY" title="跨场复盘库" description="把临场经验沉淀为可检索、可讨论的判罚案例。" actions={<><a className="button" href={exportReportURL(filters)} target="_blank" rel="noopener noreferrer" onClick={e => { if (isMockMode()) { e.preventDefault(); setBatchNotice('Mock 模式下无法生成后端离线报告，请切换真实 API 后打开。') } }}><FileText size={16} />导出复盘报告</a><button disabled={action.busy} onClick={() => void action.run(() => exportReviews('json', { match_id: filters.match_id, tag_id: filters.tag_id, review_status: filters.review_status }))}><Download size={16} />JSON</button><button disabled={action.busy} onClick={() => void action.run(() => exportReviews('csv', { match_id: filters.match_id, tag_id: filters.tag_id, review_status: filters.review_status }))}><Download size={16} />CSV</button><button disabled={action.busy} onClick={() => void action.run(() => exportReviewPackage(filters))}><Download size={16} />导出教学包 (.zip)</button></>} />
    <section className="panel search-panel">
      {stats && <div className="facet-chip-bar" role="group" aria-label="快捷筛选">
        <button type="button" className={`facet-chip ${!hasAnyFilter ? 'active' : ''}`} onClick={() => { setChecked([]); setBatchNotice(''); setFilters({ page: 1, page_size: 12 }) }}>
          全部 <span className="facet-chip-count">{stats.clip_count}</span>
        </button>
        <button type="button" className={`facet-chip ${filters.review_status === 'unreviewed' ? 'active' : ''}`} onClick={() => filter('review_status', filters.review_status === 'unreviewed' ? '' : 'unreviewed')}>
          待复盘 <span className="facet-chip-count">{unreviewedCount}</span>
        </button>
        <button type="button" className={`facet-chip ${filters.review_status === 'flagged' ? 'active' : ''}`} onClick={() => filter('review_status', filters.review_status === 'flagged' ? '' : 'flagged')}>
          重点关注 <span className="facet-chip-count">{stats.flagged_clip_count}</span>
        </button>
        <button type="button" className={`facet-chip ${filters.call_result === 'discuss' ? 'active' : ''}`} onClick={() => filter('call_result', filters.call_result === 'discuss' ? '' : 'discuss')}>
          争议待议 <span className="facet-chip-count">{stats.call_result_breakdown?.discuss ?? 0}</span>
        </button>
        {(stats.top_tags ?? []).slice(0, 4).map(tag => (
          <button key={tag.tag_id} type="button" className={`facet-chip ${filters.tag_id === tag.tag_id ? 'active' : ''}`} onClick={() => filter('tag_id', filters.tag_id === tag.tag_id ? '' : tag.tag_id)}>
            {tag.name} <span className="facet-chip-count">{tag.count}</span>
          </button>
        ))}
      </div>}
      <label className="search-field"><Search size={19} /><input aria-label="复盘关键词" placeholder="搜索片段、球队、复盘摘要或笔记…" value={filters.q ?? ''} onChange={e => filter('q', e.target.value)} /></label>
      <div className="review-filters"><label>比赛<select value={filters.match_id ?? ''} onChange={e => filter('match_id', e.target.value)}><option value="">全部比赛</option>{options.data?.matches.map(m => <option value={m.id} key={m.id}>{m.match_date} {m.home_team} vs {m.away_team}</option>)}</select></label>
        <label>吹哨裁判<select value={filters.referee_id ?? ''} onChange={e => filter('referee_id', e.target.value)}><option value="">全部裁判</option>{options.data?.referees.map(ref => <option value={ref.id} key={ref.id}>{ref.name}</option>)}</select></label>
        <label>标签大类<select value={filters.group_name ?? ''} onChange={e => filter('group_name', e.target.value)}><option value="">全部大类</option>{['犯规', '违例', '自定义'].map(name => <option key={name}>{name}</option>)}</select></label>
        <label>具体标签<select value={filters.tag_id ?? ''} onChange={e => filter('tag_id', e.target.value)}><option value="">全部标签</option>{tags.map(tag => <option key={tag.id} value={tag.id}>{tag.name}</option>)}</select></label>
        <label>复盘状态<select value={filters.review_status ?? ''} onChange={e => filter('review_status', e.target.value as SearchFilters['review_status'])}><option value="">全部状态</option>{Object.entries(reviewLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <label>判罚结论<select value={filters.call_result ?? ''} onChange={e => filter('call_result', e.target.value as SearchFilters['call_result'])}><option value="">全部结论</option>{Object.entries(callLabels).filter(([v]) => v).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <label>起点来源<select value={filters.start_source ?? ''} onChange={e => filter('start_source', e.target.value as SearchFilters['start_source'])}><option value="">全部来源</option>{Object.entries(sourceLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        <button onClick={() => { setChecked([]); setBatchNotice(''); setFilters({ page: 1, page_size: 12 }) }}>重置筛选</button>
      </div><p className="export-note">教学包应用当前全部筛选条件。单独导出的 JSON 和 CSV 按比赛、具体标签、复盘状态筛选。</p>
    </section>
    <Alert message={options.error} retry={options.reload} /><Alert message={results.error} retry={results.reload} /><Alert message={action.error} />
    <div className="section-heading results-heading"><h2>判罚案例 <span className="count">{results.data?.total ?? '—'}</span></h2><ReviewShortcuts navigation /></div>
    {batchNotice && <p className="notice" role="status">{batchNotice}</p>}
    {!results.loading && !results.error && pageIds.length > 0 && <label className="check-label mb-3"><input type="checkbox" checked={allChecked} onChange={event => setChecked(event.target.checked ? pageIds : [])} />全选当前页</label>}
    {results.loading ? <Loading /> : results.data?.items.length ? <div className="review-grid">{results.data.items.map(item => <article className="review-card" key={item.clip.id}>
      <div className="flex items-center justify-between gap-2 px-4 py-2">
        <label className="check-label"><input type="checkbox" aria-label={`勾选片段 ${item.clip.title} · ${item.match_brief.home_team} vs ${item.match_brief.away_team}`} checked={checked.includes(item.clip.id)} onChange={event => setChecked(current => event.target.checked ? [...current, item.clip.id] : current.filter(id => id !== item.clip.id))} />选择片段</label>
        {item.clip.status === 'ready' && <a className="icon-button" href={clipDownloadURL(item.clip)} download={item.clip.filename || `${item.clip.title || item.clip.id}.mp4`} aria-label={`下载片段 ${item.clip.filename || item.clip.title}`} title="下载片段"><Download size={15} /></a>}
      </div>
      <button className="review-card-open" aria-label={`播放复盘 ${item.clip.title}`} onClick={() => setSelected(item.clip)}><div className="clip-preview"><ClipThumbnail clip={item.clip} /><span className="play-icon"><Play size={23} fill="currentColor" /></span><span className="clip-duration">{(item.clip.end_sec - item.clip.start_sec).toFixed(1)}s</span></div>
        <div className="review-card-body"><div className="flex items-center justify-between gap-2"><span className={`badge review-${item.review?.review_status ?? 'unreviewed'}`}>{item.review?.review_status === 'flagged' && <Star size={12} />}{reviewLabels[item.review?.review_status ?? 'unreviewed']}</span><span className="muted">{item.match_brief.match_date}</span></div><h3>{item.clip.title || '未命名片段'}</h3>{item.clip.filename && <p className="muted break-all text-xs">{item.clip.filename}</p>}<p className="muted">{item.match_brief.home_team} vs {item.match_brief.away_team} · {timeLabel(item.clip.start_sec)}</p><p className="review-summary">{item.review?.summary || '等待复盘记录'}</p><div className="flex flex-wrap gap-2">{item.review?.tags.map(tag => <span className="tag-small" key={tag.id}>{tag.name}</span>)}<SourceBadge source={item.whistle_event_brief?.start_source ?? 'manual'} /></div></div>
      </button></article>)}</div> : !results.error && <Empty>没有匹配的复盘片段，请调整筛选。</Empty>}
    <div className="pagination"><button disabled={(filters.page ?? 1) <= 1 || results.loading} onClick={() => filter('page', (filters.page ?? 1) - 1)}>上一页</button><span>第 {filters.page ?? 1} / {Math.max(1, Math.ceil((results.data?.total ?? 0) / 12))} 页</span><button disabled={!results.data || (filters.page ?? 1) * 12 >= results.data.total || results.loading} onClick={() => filter('page', (filters.page ?? 1) + 1)}>下一页</button></div>
    {!results.loading && !results.error && checkedIds.length > 0 && <ReviewBatchToolbar ids={checkedIds} groups={options.data?.tags ?? []}
      onClear={() => setChecked([])} onDone={(message, deleted) => {
        setChecked([])
        setBatchNotice(message)
        if (deleted && checkedIds.length === items.length && (filters.page ?? 1) > 1) setFilters(current => ({ ...current, page: (current.page ?? 1) - 1 }))
        else results.reload()
      }} />}
    {selected && <ReviewDrawer key={selected.id} clip={selected} onClose={() => setSelected(undefined)} onSaved={results.reload} navigation onPrevious={!results.loading && selectedIndex > 0 ? () => setSelected(items[selectedIndex - 1].clip) : undefined} onNext={!results.loading && selectedIndex >= 0 && selectedIndex < items.length - 1 ? () => setSelected(items[selectedIndex + 1].clip) : undefined} />}
  </>
}
