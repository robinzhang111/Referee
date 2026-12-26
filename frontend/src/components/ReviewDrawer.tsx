import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Camera, Download, Sparkles, Trash2 } from 'lucide-react'
import { api, clipDownloadURL, clipURL, isMockMode } from '../api'
import { callLabels, reviewLabels, type AgentAnalyzeResponse, type ClipKeyframeOut, type ClipOut, type ReviewInput, type ReviewOut, type TagGroup, type Referee, type ReviewRevision } from '../types/api'
import ProVideoPlayer from './ProVideoPlayer'
import KeyframeAnnotator from './KeyframeAnnotator'
import TagPicker from './TagPicker'
import ClipThumbnail from './ClipThumbnail'
import ReviewShortcuts, { isReviewInput } from './ReviewShortcuts'
import { Alert, Loading, Modal, timeLabel, useAction, useResource } from './ui'

interface ReviewDrawerProps { clip: ClipOut; onClose: () => void; onSaved: () => void; onPrevious?: () => void; onNext?: () => void; navigation?: boolean }
export default function ReviewDrawer({ clip, onClose, onSaved, onPrevious, onNext, navigation = false }: ReviewDrawerProps) {
  const [recut, setRecut] = useState<ClipOut>()
  const current = recut?.id === clip.id ? recut : clip
  const resource = useResource(async () => {
    const [review, tags, refs, revisions, keyframes] = await Promise.all([
      api.review(clip.id), api.tags(), api.referees(), api.revisions(clip.id),
      api.keyframes(clip.id).catch(() => ({ items: [] as ClipKeyframeOut[] })),
    ])
    return { review, tags: tags.groups, refs: refs.items, revisions: revisions.items, keyframes: keyframes.items }
  }, [clip.id])
  return <Modal title={`片段复盘 · ${current.title || '未命名片段'}`} drawer onClose={onClose}><Alert message={resource.error} retry={resource.reload} />{resource.loading && <Loading />}{resource.data && <ReviewEditor key={clip.id} clip={current} initial={resource.data} onSaved={onSaved} onRecut={updated => { setRecut(updated); onSaved() }} onPrevious={onPrevious} onNext={onNext} navigation={navigation} />}</Modal>
}
const BUILTIN_POSITIONS = ['前导裁判', '追踪裁判', '中央裁判'] as const

interface ReviewData { review: ReviewOut; tags: TagGroup[]; refs: Referee[]; revisions: ReviewRevision[]; keyframes: ClipKeyframeOut[] }
function ReviewEditor({ clip, initial, onSaved, onRecut, onPrevious, onNext, navigation }: Pick<ReviewDrawerProps, 'clip' | 'onSaved' | 'onPrevious' | 'onNext' | 'navigation'> & { initial: ReviewData; onRecut: (clip: ClipOut) => void }) {
  const [form, setForm] = useState<ReviewInput>(initial.review), [groups, setGroups] = useState(initial.tags), [refs, setRefs] = useState<Referee[]>(initial.refs), [revisions, setRevisions] = useState(initial.revisions), [keyframes, setKeyframes] = useState<ClipKeyframeOut[]>(initial.keyframes), [saved, setSaved] = useState(false)
  const initialRefName = initial.refs.find(r => r.id === initial.review.whistle_referee_id)?.name ?? ''
  const [selectedPosition, setSelectedPosition] = useState<string>(
    (BUILTIN_POSITIONS as readonly string[]).includes(initialRefName) ? initialRefName : (initial.review.whistle_referee_id ?? ''),
  )
  const [annotating, setAnnotating] = useState(false)
  const [agentResult, setAgentResult] = useState<AgentAnalyzeResponse | null>(null)
  const action = useAction(), kfAction = useAction(), agentAction = useAction(), video = useRef<HTMLVideoElement>(null), formRef = useRef<HTMLFormElement>(null), saving = useRef(false)
  const media = useResource(() => api.media(clip.match_id), [clip.match_id])
  const mediaItem = media.data?.items.find(item => item.id === clip.media_id)
  const fps = mediaItem?.fps
  const mediaDuration = mediaItem?.duration_sec ?? Number.POSITIVE_INFINITY
  const mock = isMockMode()
  const [playError, setPlayError] = useState('')
  const recut = useAction()
  const [start, setStart] = useState(String(clip.start_sec))
  const [end, setEnd] = useState(String(clip.end_sec))
  const [title, setTitle] = useState(clip.title)
  const [recutSaved, setRecutSaved] = useState(false)
  const busy = action.busy || recut.busy || kfAction.busy
  function runRecut(nextStart: number, nextEnd: number) {
    if (busy) return
    const safeStart = Math.max(0, Number(nextStart.toFixed(2)))
    const safeEnd = Number(Math.min(mediaDuration, nextEnd).toFixed(2))
    if (!(safeEnd > safeStart + 0.1)) { setPlayError('重切区间至少需要 0.1 秒，请先调整播放位置。'); return }
    video.current?.pause()
    setRecutSaved(false)
    void recut.run(async () => {
      const updated = await api.recutClip(clip.id, { start_sec: safeStart, end_sec: safeEnd, title })
      setStart(String(updated.start_sec))
      setEnd(String(updated.end_sec))
      setPlayError('')
      setRecutSaved(true)
      onRecut(updated)
    })
  }
  function currentMediaTime() {
    const raw = video.current?.currentTime ?? 0
    return mock ? raw : clip.start_sec + raw
  }
  const set = <K extends keyof ReviewInput>(key: K, value: ReviewInput[K]) => { setSaved(false); setForm(f => ({ ...f, [key]: value })) }
  async function persistReview(advanceNext = false) {
    if (saving.current || busy) return
    saving.current = true
    try {
      let ok = false
      await action.run(async () => {
        let whistleRefId: string | null = form.whistle_referee_id
        if (!selectedPosition) {
          whistleRefId = null
        } else if ((BUILTIN_POSITIONS as readonly string[]).includes(selectedPosition)) {
          let existing = refs.find(r => r.name === selectedPosition)
          if (!existing) {
            existing = await api.createReferee({ name: selectedPosition, level: '固定站位', notes: '' })
            setRefs(current => [...current, existing!])
          }
          whistleRefId = existing.id
        } else {
          whistleRefId = selectedPosition
        }
        const payload: ReviewInput = { review_status: form.review_status, call_result: form.call_result, whistle_referee_id: whistleRefId, summary: form.summary, notes: form.notes, tag_ids: form.tag_ids }
        await api.saveReview(clip.id, payload)
        setRevisions((await api.revisions(clip.id)).items)
        setSaved(true)
        onSaved()
        ok = true
      })
      if (ok && advanceNext && onNext) onNext()
    } finally {
      saving.current = false
    }
  }
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing) return
      const key = event.key.toLowerCase()
      if ((event.ctrlKey || event.metaKey) && !event.altKey && key === 's') {
        event.preventDefault()
        if (!event.repeat && !busy && !saving.current) formRef.current?.requestSubmit()
        return
      }
      if (isReviewInput(event.target) || event.ctrlKey || event.altKey || event.metaKey || event.repeat) return
      if (['j', 'arrowdown', 'k', 'arrowup'].includes(key)) {
        if (!navigation) return
        event.preventDefault()
        if (!busy) (key === 'j' || key === 'arrowdown' ? onNext : onPrevious)?.()
      }
      if (event.code === 'Space' || event.key === ' ') {
        event.preventDefault()
        if (clip.status !== 'ready') return
        if (video.current?.paused) void video.current.play().catch(() => setPlayError('无法播放当前片段，请使用播放器重试。'))
        else video.current?.pause()
      }
      const result = ({ '1': 'correct', '2': 'missed', '3': 'incorrect', '4': 'discuss' } as const)[event.key as '1' | '2' | '3' | '4']
      if (result) { event.preventDefault(); set('call_result', result) }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  }, [busy, clip.status, navigation, onNext, onPrevious])
  return <>
    <div className="review-tools">{navigation && <div className="flex gap-2"><button disabled={!onPrevious || busy} onClick={onPrevious}>上一条</button><button disabled={!onNext || busy} onClick={onNext}>下一条</button></div>}<ReviewShortcuts navigation={navigation} /></div>
    <ProVideoPlayer videoRef={video} className="review-video" fps={fps} boundPlayback={mock}
      segment={mock ? [clip.start_sec, clip.end_sec] : [0, clip.end_sec - clip.start_sec]}
      src={clip.status === 'ready' ? clipURL(clip) : undefined} />
    {clip.status !== 'ready' && <p className="notice">片段{clip.status === 'failed' ? '生成失败' : '正在生成'}，可先编辑复盘记录。</p>}
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <p className="muted">原片 {timeLabel(clip.start_sec)} – {timeLabel(clip.end_sec)} · {(clip.end_sec - clip.start_sec).toFixed(1)} 秒</p>
        {clip.filename && <p className="muted break-all text-xs">{clip.filename}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy || agentAction.busy}
          onClick={() => void agentAction.run(async () => {
            const res = await api.analyzeClipWithAgent({
              clip_id: clip.id,
              media_id: clip.media_id,
              event_id: clip.whistle_event_id,
              start_sec: clip.start_sec,
              end_sec: clip.end_sec,
              query_hint: [clip.title, form.summary].filter(Boolean).join(' '),
              backend_mode: 'mock',
            })
            setAgentResult(res)
          })}
        >
          <Sparkles size={15} />{agentAction.busy ? 'Agent 研判中…' : '运行多模态 Agent 辅助研判'}
        </button>
        {clip.status === 'ready' && <a className="button" href={clipDownloadURL(clip)} download={clip.filename || `${clip.title || clip.id}.mp4`}><Download size={15} />下载片段</a>}
        <button type="button" disabled={busy || clip.status !== 'ready'} onClick={() => { video.current?.pause(); setAnnotating(true) }}><Camera size={15} />定格标注当前帧</button>
      </div>
    </div>
    <div className="quick-recut-bar" role="group" aria-label="快捷延展重切">
      <button type="button" disabled={busy || clip.start_sec <= 0} onClick={() => runRecut(clip.start_sec - 2, clip.end_sec)}>开头提前 2 秒</button>
      <button type="button" disabled={busy || clip.end_sec >= mediaDuration} onClick={() => runRecut(clip.start_sec, clip.end_sec + 2)}>结尾延后 2 秒</button>
      <button type="button" disabled={busy || clip.status !== 'ready'} onClick={() => runRecut(currentMediaTime(), clip.end_sec)}>当前点设为起点</button>
      <button type="button" disabled={busy || clip.status !== 'ready'} onClick={() => runRecut(clip.start_sec, currentMediaTime())}>当前点设为终点</button>
      {recutSaved && <span className="success" role="status">片段已重新截取</span>}
    </div>
    <Alert message={recut.error} />
    <Alert message={playError} />
    <Alert message={kfAction.error} />
    <Alert message={agentAction.error} />
    {agentResult && (
      <section className="agent-drawer-card" aria-label="多模态 Agent 辅助研判结果">
        <div className="agent-list-row">
          <strong><Sparkles size={14} /> Agent 辅助研判：{agentResult.predicted_call_label}（{Math.round(agentResult.confidence * 100)}%）</strong>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const ruleText = agentResult.cited_rules.map(r => `${r.rule_id} ${r.title}`).join('；')
                set('summary', `${agentResult.predicted_call_label}（Agent 置信度 ${Math.round(agentResult.confidence * 100)}%）`)
                set('notes', [agentResult.reasoning_zh, ruleText ? `引用条款：${ruleText}` : ''].filter(Boolean).join('\n'))
              }}
            >
              采纳建议到复盘
            </button>
            <Link className="button" to={`/agent-eval?trace_id=${encodeURIComponent(agentResult.trace_id)}`}>查看 Trace</Link>
          </div>
        </div>
        <p className="muted text-xs">
          建议区间：{timeLabel(agentResult.suggested_start_sec)} – {timeLabel(agentResult.suggested_end_sec)} · 耗时 {agentResult.total_latency_ms}ms · {agentResult.steps.length} 步工具调用
        </p>
        <p className="text-sm">{agentResult.reasoning_zh}</p>
        {agentResult.cited_rules.length > 0 && (
          <div className="agent-tag-row">
            {agentResult.cited_rules.map(rule => (
              <span key={rule.rule_id} className="badge">{rule.rule_id} · {rule.article_no} {rule.title}</span>
            ))}
          </div>
        )}
      </section>
    )}
    {keyframes.length > 0 && <section className="keyframe-section" aria-label="关键帧标注">
      <h3>关键帧标注 <span className="count">{keyframes.length}</span></h3>
      <div className="keyframe-grid">
        {keyframes.map(kf => <figure className="keyframe-card" key={kf.id}>
          <img src={kf.image_url} alt={kf.caption || `关键帧 ${timeLabel(kf.frame_sec)}`} />
          <figcaption className="keyframe-card-body">
            <div className="keyframe-card-top">
              <span className="badge">{timeLabel(kf.frame_sec)}</span>
              <button type="button" className="icon-button" aria-label={`删除标注帧 ${timeLabel(kf.frame_sec)}`} disabled={busy}
                onClick={() => void kfAction.run(async () => { await api.deleteKeyframe(clip.id, kf.id); setKeyframes(prev => prev.filter(item => item.id !== kf.id)) })}><Trash2 size={14} /></button>
            </div>
            {kf.caption && <span className="muted break-words">{kf.caption}</span>}
          </figcaption>
        </figure>)}
      </div>
    </section>}
    <details className="history"><summary>微调起止时间重切</summary>
      <ClipThumbnail clip={clip} />
      <form onSubmit={event => {
        event.preventDefault()
        if (busy) return
        video.current?.pause()
        setRecutSaved(false)
        void recut.run(async () => {
          const updated = await api.recutClip(clip.id, { start_sec: Number(start), end_sec: Number(end), title })
          setPlayError('')
          setRecutSaved(true)
          onRecut(updated)
        })
      }}>
        <div className="form-grid">
          <label>重切起点（秒）<input type="number" required min={0} step="any" value={start} onChange={event => setStart(event.target.value)} /></label>
          <label>重切终点（秒）<input type="number" required min={0} step="any" value={end} onChange={event => setEnd(event.target.value)} /></label>
        </div>
        <label>片段标题<input value={title} onChange={event => setTitle(event.target.value)} /></label>
        <Alert message={recut.error} />
        <button disabled={busy || !start || !end || Number(start) >= Number(end)}>{recut.busy ? '正在重新截取…' : '重新截取'}</button>
      </form>
    </details>
    <form ref={formRef} onSubmit={e => { e.preventDefault(); void persistReview(false) }}>
      <div className="form-grid"><label>复盘状态<select value={form.review_status} onChange={e => set('review_status', e.target.value as ReviewInput['review_status'])}>{Object.entries(reviewLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>判罚结论<select value={form.call_result} onChange={e => set('call_result', e.target.value as ReviewInput['call_result'])}>{Object.entries(callLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label></div>
      <label>吹哨裁判<select value={selectedPosition} onChange={e => {
        const val = e.target.value
        setSelectedPosition(val)
        const matched = refs.find(r => r.name === val || r.id === val)
        set('whistle_referee_id', matched ? matched.id : (val || null))
      }}><option value="">未指定</option>{BUILTIN_POSITIONS.map(pos => <option key={pos} value={pos}>{pos}</option>)}{initialRefName && !(BUILTIN_POSITIONS as readonly string[]).includes(initialRefName) && initial.review.whistle_referee_id && <option value={initial.review.whistle_referee_id}>{initialRefName}</option>}</select></label>
      <TagPicker groups={groups} value={form.tag_ids} onChange={ids => set('tag_ids', ids)} onCreated={() => void action.run(async () => setGroups((await api.tags()).groups))} />
      <label>复盘摘要<input value={form.summary} onChange={e => set('summary', e.target.value)} placeholder="本次判罚的核心观察" /></label>
      <label>复盘笔记<textarea rows={4} value={form.notes} onChange={e => set('notes', e.target.value)} placeholder="位置、视角、判罚依据与改进建议" /></label>
      <Alert message={action.error} /><div className="flex flex-wrap items-center gap-3"><button className="primary" disabled={busy}>{action.busy ? '保存中…' : '保存复盘'}</button>{navigation && onNext && <button type="button" disabled={busy} onClick={() => void persistReview(true)}>保存并下一条</button>}{saved && <span className="success" role="status">已保存并追加修订记录</span>}</div>
    </form>
    {annotating && <KeyframeAnnotator videoEl={video.current} frameSec={video.current?.currentTime ?? 0} busy={kfAction.busy} onClose={() => setAnnotating(false)} onSave={async (blob, frameSec, caption) => {
      const created = await api.uploadKeyframe(clip.id, blob, frameSec, caption)
      setKeyframes(prev => [...prev, created])
    }} />}
    <details className="history"><summary>历史修订 · {revisions.length} 个版本</summary>{revisions.length ? [...revisions].reverse().map(revision => <div className="revision" key={revision.version}><strong>版本 {revision.version}</strong><span className="muted">{new Date(revision.created_at).toLocaleString('zh-CN')}</span><pre>{JSON.stringify(revision.snapshot, null, 2)}</pre></div>) : <p className="muted">尚无保存历史</p>}</details>
  </>
}
