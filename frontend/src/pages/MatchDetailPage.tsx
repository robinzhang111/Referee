import { useState, type ChangeEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Clapperboard, FolderOpen, Link2, Pencil, Trash2, Upload, FileText, Download } from 'lucide-react'
import { api, clipDownloadURL, isMockMode, matchReportURL, mediaURL, uploadMedia } from '../api'
import type { ClipOut, MediaFileOut } from '../types/api'
import { callLabels, reviewLabels } from '../types/api'
import MatchFormModal from '../components/MatchFormModal'
import ScoresheetLightbox, { isScoresheetImage } from '../components/ScoresheetLightbox'
import ReviewDrawer from '../components/ReviewDrawer'
import ClipThumbnail from '../components/ClipThumbnail'
import AutoPipelineProgress from '../components/AutoPipelineProgress'
import { Alert, ConfirmDialog, CopyPathButton, Empty, Loading, Modal, PageHeading, timeLabel, useAction, useResource } from '../components/ui'

export default function MatchDetailPage() {
  const { matchId = '' } = useParams()
  const defaults = useResource(api.pipelineDefaults)
  const [autoOverride, setAutoOverride] = useState<boolean>()
  const [archived, setArchived] = useState<MediaFileOut[]>([])
  const [autoRuns, setAutoRuns] = useState<{ id: string; media: MediaFileOut }[]>([])
  const autoClip = autoOverride ?? ((defaults.data?.auto_process_on_upload ?? false) &&
                                     (defaults.data?.auto_clip_on_upload ?? false))
  const autoProcess = autoOverride ?? (defaults.data?.auto_process_on_upload ?? false)
  const resource = useResource(async () => {
    const [match, media, clips] = await Promise.all([api.match(matchId), api.media(matchId), api.clips(matchId)])
    return { match, media: media.items, clips: clips.items }
  }, [matchId])
  const [editing, setEditing] = useState(false), [linking, setLinking] = useState(false), [preview, setPreview] = useState<MediaFileOut>(), [editMedia, setEditMedia] = useState<MediaFileOut>(), [clip, setClip] = useState<ClipOut>()
  const [deleting, setDeleting] = useState<{ kind: 'media' | 'clip'; id: string; name: string }>(), [progress, setProgress] = useState<{ name: string; value: number }>(), [notice, setNotice] = useState('')
  const action = useAction()
  async function upload(event: ChangeEvent<HTMLInputElement>, scoresheet = false) {
    const files = Array.from(event.target.files ?? []); event.target.value = ''
    if (!files.length) return
    if (!scoresheet) setArchived([])
    await action.run(async () => {
      let duplicateCount = 0
      try {
        for (const file of files) {
          setProgress({ name: file.name, value: 0 })
          const result = await uploadMedia(matchId, file, scoresheet ? 'scoresheet' : '',
            value => setProgress({ name: file.name, value }),
            scoresheet ? undefined : { auto_process: autoProcess, auto_clip: autoClip })
          if (result.auto_run_id) setAutoRuns(current => [...current, { id: result.auto_run_id!, media: result.media }])
          if (!scoresheet && !result.auto_run_id && ['video', 'audio'].includes(result.media.media_type)) {
            setArchived(current => current.some(item => item.id === result.media.id) ? current : [...current, result.media])
          }
          if (result.duplicate) duplicateCount++
        }
        setNotice(`已处理 ${files.length} 份素材${duplicateCount ? `，其中 ${duplicateCount} 份重复素材已跳过` : ''}。`)
      } finally { setProgress(undefined); resource.reload() }
    })
  }
  if (resource.loading && !resource.data) return <Loading />
  if (!resource.data) return <Alert message={resource.error} retry={resource.reload} />
  const { match, media, clips } = resource.data, scoresheet = media.find(m => m.media_type === 'scoresheet')
  return <><Link className="back-link" to="/matches">返回比赛档案</Link><PageHeading eyebrow={`${match.match_format} / ${match.game_number || 'MATCH'}`} title={`${match.home_team} vs ${match.away_team}`} description={`${match.event_name} · ${match.match_date} ${match.match_time} · ${match.group_name}`} actions={<><button onClick={() => setEditing(true)}><Pencil size={16} />编辑档案</button><a className="button" href={matchReportURL(match.id)} target="_blank" rel="noopener noreferrer" onClick={e => { if (isMockMode()) { e.preventDefault(); setNotice('Mock 模式下无法生成后端离线报告，请切换真实 API 后打开。') } }}><FileText size={16} />复盘报告 (HTML/PDF)</a><Link className="button primary" to={`/workbench?match_id=${match.id}`}><Clapperboard size={17} />进入截片台</Link></>} />
    <Alert message={action.error} />{notice && <p className="notice" role="status">{notice}</p>}
    <div className="detail-grid"><section className="panel"><h2>临场记录</h2><div className="score-display">{match.score || '未记录比分'}</div><dl className="detail-list">{[['胜方', match.winner], ['犯规次数', match.foul_counts], ['执裁组', Object.entries(match.officials).map(([role, ref]) => `${role} ${ref?.name}`).join(' / ')], ['T / D / U', match.tdu_notes], ['特殊情况', match.special_incidents], ['备注', match.notes]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || '—'}</dd></div>)}{(match.storage_path || match.storage_folder) && <div><dt>数据目录</dt><dd className="flex flex-wrap items-center gap-2"><span className="break-all">{match.storage_path || `比赛数据/${match.storage_folder}`}</span><CopyPathButton value={match.storage_path || `比赛数据/${match.storage_folder}`} label="复制本场数据目录" /></dd></div>}</dl></section>
      <section className="panel"><div className="section-heading"><h2>记录表</h2><label className={`button ${action.busy ? 'disabled' : ''}`}><Upload size={15} />{scoresheet ? '替换记录表' : '上传记录表'}<input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.xlsx,.xls" disabled={action.busy} onChange={event => void upload(event, true)} hidden /></label></div>
        {scoresheet ? <div className="scoresheet">{isScoresheetImage(scoresheet.original_name) ? <button className="scoresheet-thumb" aria-label="放大记录表" onClick={() => setPreview(scoresheet)}><img src={mediaURL(scoresheet)} alt="记录表缩略图" /></button> : <FileText size={45} />}<strong>{scoresheet.display_name}</strong><p className="muted">每场仅保留一份当前记录表</p><div className="flex gap-2"><button onClick={() => setPreview(scoresheet)}>预览记录表</button><a className="button" href={scoresheet.download_url} download><Download size={15} />下载</a></div></div> : <Empty>上传 PDF、图片或 Excel 记录表</Empty>}
      </section></div>
    <section className="panel mt-6"><div className="section-heading"><div><h2>比赛素材 <span className="count">{media.length}</span></h2><p className="muted">多机位视频与音频统一归档；大体积整场录像支持免复制直连。</p></div><div className="flex flex-wrap gap-2"><button type="button" disabled={action.busy} onClick={() => setLinking(true)}><Link2 size={16} />关联本机大视频（免复制）</button><label className={`button primary ${action.busy ? 'disabled' : ''}`}><Upload size={16} />上传素材<input type="file" accept="video/*,audio/*" multiple disabled={action.busy} onChange={event => void upload(event)} hidden /></label></div></div>
      {progress && <div className="upload-progress" role="status">正在上传 {progress.name} · {Math.round(progress.value * 100)}%<progress max={1} value={progress.value} /></div>}
      <div className="flex flex-wrap gap-2">
        <label><input type="checkbox" disabled={action.busy} checked={autoClip} onChange={event => setAutoOverride(event.target.checked)} /> 上传后自动扫描整场并截片</label>
        {autoProcess && !autoClip && <span className="muted">当前默认仅识别</span>}
        {defaults.data && <span className="badge">检测器：{defaults.data.resolved.whistle_detector} + {defaults.data.resolved.possession_detector}</span>}
      </div>
      <Alert message={defaults.error} retry={defaults.reload} />
      {archived.some(item => item.match_id === matchId) && <div className="notice">
        <p>录像已归档，前往按记忆时间定向找片。</p>
        <div className="mt-2 flex flex-wrap gap-2">{archived.filter(item => item.match_id === matchId).map(item =>
          <Link key={item.id} className="button primary" to={`/workbench?match_id=${matchId}&media_id=${item.id}`}>定向找片 · {item.display_name}</Link>
        )}</div>
      </div>}
      {autoRuns.filter(run => run.media.match_id === matchId).map(run => <AutoPipelineProgress key={run.id}
        runId={run.id} name={run.media.display_name} workbench={`/workbench?match_id=${matchId}&media_id=${run.media.id}`}
        onSettled={resource.reload} />)}
      <div className="media-list">{media.filter(m => m.media_type !== 'scoresheet').map(item => <div className="media-row" key={item.id}><div className="media-icon"><Clapperboard size={23} /></div><div className="grow min-w-0"><div className="flex flex-wrap items-center gap-2"><strong className="break-words">{item.display_name}</strong>{item.source_mode === 'linked' && <span className="badge">本机直连</span>}</div><p className="muted">{item.camera_label || '未标记机位'} · {item.period_label || '未标记节次'} · {(item.file_size / 1048576).toFixed(1)} MB{item.duration_sec != null && ` · ${timeLabel(item.duration_sec)}`}</p></div><div className="row-actions">{['video', 'audio'].includes(item.media_type) && <Link className="button" to={`/workbench?match_id=${match.id}&media_id=${item.id}`}>截片</Link>}<button onClick={() => setPreview(item)}>预览</button><button className="icon-button" aria-label={`编辑素材 ${item.display_name}`} onClick={() => setEditMedia(item)}><Pencil size={16} /></button><button className="icon-button" aria-label={`删除素材 ${item.display_name}`} onClick={() => setDeleting({ kind: 'media', id: item.id, name: item.display_name })}><Trash2 size={16} /></button></div></div>)}</div>
      {!media.some(m => m.media_type !== 'scoresheet') && <Empty>暂无视频或音频素材</Empty>}
    </section>
    <section className="panel mt-6"><div className="section-heading"><h2>本场片段与复盘 <span className="count">{clips.length}</span></h2><button onClick={resource.reload}>刷新片段</button></div>{clips.length ? <div className="clip-list">{clips.map(item => <div className="clip-row" key={item.id}><ClipThumbnail clip={item} /><div className="grow min-w-0"><strong className="break-words">{item.title || '未命名片段'}</strong>{item.filename && <p className="muted break-all text-xs">{item.filename}</p>}<p className="muted">{timeLabel(item.start_sec)} – {timeLabel(item.end_sec)} · {item.status === 'ready' ? '片段就绪' : item.status === 'failed' ? '生成失败' : '生成中'} · {reviewLabels[item.review?.review_status ?? 'unreviewed']} · {callLabels[item.review?.call_result ?? '']}</p></div><button onClick={() => setClip(item)}>播放与复盘</button>{item.status === 'ready' && <a className="icon-button" href={clipDownloadURL(item)} download={item.filename || `${item.title || item.id}.mp4`} aria-label={`下载片段 ${item.filename || item.title}`} title="下载片段"><Download size={16} /></a>}<button className="icon-button" aria-label={`删除片段 ${item.title}`} onClick={() => setDeleting({ kind: 'clip', id: item.id, name: item.title })}><Trash2 size={16} /></button></div>)}</div> : <Empty>还没有片段。进入截片台，从哨声或手动区间生成。</Empty>}</section>
    {editing && <MatchFormModal match={match} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); resource.reload() }} />}
    {clip && <ReviewDrawer clip={clip} onClose={() => setClip(undefined)} onSaved={resource.reload} />}
    {preview && preview.media_type === 'scoresheet' && isScoresheetImage(preview.original_name) ? <ScoresheetLightbox src={mediaURL(preview)} title={preview.display_name} onClose={() => setPreview(undefined)} /> : preview && <Modal title={preview.display_name} onClose={() => setPreview(undefined)}>{preview.media_type === 'video' || preview.media_type === 'audio' ? <video className="review-video" controls src={mediaURL(preview)} /> : /\.(png|jpe?g|webp)$/i.test(preview.original_name) ? <img className="scoresheet-image" src={preview.stream_url} alt="比赛记录表" /> : /\.pdf$/i.test(preview.original_name) ? <iframe className="document-preview" title="比赛记录表预览" src={preview.stream_url} /> : <p>此格式请下载后查看。</p>}<a className="button mt-4" href={preview.download_url} download>下载原始文件</a></Modal>}
    {editMedia && <MediaEdit media={editMedia} onClose={() => setEditMedia(undefined)} onSaved={() => { setEditMedia(undefined); resource.reload() }} />}
    {linking && <LinkMediaModal matchId={matchId} autoProcess={autoProcess} autoClip={autoClip} onClose={() => setLinking(false)} onLinked={res => {
      setLinking(false)
      if (res.auto_run_id) setAutoRuns(current => [...current, { id: res.auto_run_id!, media: res.media }])
      else if (['video', 'audio'].includes(res.media.media_type)) setArchived(current => current.some(item => item.id === res.media.id) ? current : [...current, res.media])
      setNotice(res.duplicate ? '该本机文件已关联过，已跳过重复入库。' : `已免复制直连「${res.media.display_name}」，删除比赛不会影响原片。`)
      resource.reload()
    }} />}
    {deleting && <ConfirmDialog title={`删除${deleting.kind === 'clip' ? '片段' : '素材'}`} description={`确认删除「${deleting.name}」及其关联记录？此操作无法撤销。`} busy={action.busy} error={action.error} onCancel={() => setDeleting(undefined)} onConfirm={() => void action.run(async () => { if (deleting.kind === 'clip') await api.deleteClip(deleting.id); else await api.deleteMedia(deleting.id); setDeleting(undefined); resource.reload() })} />}
  </>
}
function MediaEdit({ media, onClose, onSaved }: { media: MediaFileOut; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ display_name: media.display_name, camera_label: media.camera_label, period_label: media.period_label, notes: media.notes }), action = useAction()
  return <Modal title="编辑素材信息" busy={action.busy} onClose={onClose} actions={<button form="media-form" type="submit" className="primary" disabled={action.busy}>保存素材</button>}><form id="media-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { await api.updateMedia(media.id, form); onSaved() }) }}>{(['display_name', 'camera_label', 'period_label', 'notes'] as const).map((key, i) => <label key={key}>{['显示名称', '机位', '节次', '备注'][i]}<input required={key === 'display_name'} value={form[key]} onChange={e => setForm({ ...form, [key]: e.target.value })} /></label>)}<Alert message={action.error} /></form></Modal>
}
function LinkMediaModal({ matchId, autoProcess, autoClip, onClose, onLinked }: {
  matchId: string; autoProcess: boolean; autoClip: boolean; onClose: () => void
  onLinked: (res: Awaited<ReturnType<typeof api.linkMedia>>) => void
}) {
  const [sourcePath, setSourcePath] = useState(''), [camera, setCamera] = useState(''), [period, setPeriod] = useState('')
  const [picking, setPicking] = useState(false)
  const action = useAction()
  async function browseLocal() {
    setPicking(true)
    try {
      await action.run(async () => {
        const result = await api.pickLocalFile('video')
        if (!result.cancelled && result.path) setSourcePath(result.path)
      })
    } finally { setPicking(false) }
  }
  return <Modal title="关联本机大视频（免复制）" busy={action.busy || picking} onClose={onClose} actions={<button form="link-media-form" type="submit" className="primary" disabled={action.busy || picking || !sourcePath.trim()}>{action.busy ? '关联中…' : '确认直连'}</button>}>
    <p className="muted mb-3">点击「浏览本机视频…」直接选择文件，或粘贴路径（支持带双引号）。无需拷贝原片，1 秒入库；删除素材或比赛时绝不会删除您的本机原片。</p>
    <form id="link-media-form" onSubmit={e => {
      e.preventDefault()
      void action.run(async () => {
        const res = await api.linkMedia(matchId, { source_path: sourcePath, camera_label: camera, period_label: period, auto_process: autoProcess, auto_clip: autoClip })
        onLinked(res)
      })
    }}>
      <label>本机文件路径
        <div className="flex gap-2">
          <input className="grow" required value={sourcePath} onChange={e => setSourcePath(e.target.value)} placeholder='例如："D:\比赛录像\WCBA_全场.mp4"' />
          <button type="button" disabled={action.busy || picking} onClick={() => void browseLocal()}><FolderOpen size={15} />{picking ? '选择中…' : '浏览本机视频…'}</button>
        </div>
      </label>
      <div className="form-grid">
        <label>机位（可选）<input value={camera} onChange={e => setCamera(e.target.value)} placeholder="主机位 / 广角" /></label>
        <label>节次（可选）<input value={period} onChange={e => setPeriod(e.target.value)} placeholder="全场 / Q1" /></label>
      </div>
      <Alert message={action.error} />
    </form>
  </Modal>
}
