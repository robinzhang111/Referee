import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Check, Clapperboard, Download, Flag, Layers, Play, RefreshCw, Scissors, Search, SlidersHorizontal, Volume2, WandSparkles, X } from 'lucide-react'
import { api, clipDownloadURL, mediaURL, subscribeRun } from '../api'
import { sensitivityLabels, type AnalysisInput, type ClipOut, type MediaFileOut, type RunProgress, type SearchWindow, type TableZone, type TargetedSearchOut, type WhistleEventOut, type WhistleSensitivity } from '../types/api'
import BoundaryEvidence from '../components/BoundaryEvidence'
import TableZonePicker from '../components/TableZonePicker'
import TargetedSearch from '../components/TargetedSearch'
import ClipThumbnail from '../components/ClipThumbnail'
import ReviewDrawer from '../components/ReviewDrawer'
import ProVideoPlayer from '../components/ProVideoPlayer'
import WaveformTimeline, { clampRange } from '../components/WaveformTimeline'
import TeamTimeline from '../components/TeamTimeline'
import ProcessBar, { type ProcessSummary } from '../components/ProcessBar'
import { Alert, Empty, Loading, PageHeading, timeLabel, useAction, useResource } from '../components/ui'

type InspectorTab = 'clips' | 'candidates'

export default function WorkbenchPage() {
  const [params, setParams] = useSearchParams(), matches = useResource(api.matches)
  const matchId = params.get('match_id') || matches.data?.items[0]?.id || ''
  const media = useResource(() => matchId ? api.media(matchId) : Promise.resolve({ items: [] }), [matchId])
  const playable = media.data?.items.filter(item => item.media_type === 'video' || item.media_type === 'audio') ?? []
  const selectedMedia = playable.find(item => item.id === params.get('media_id')) ?? playable[0]
  return <><PageHeading eyebrow="CLIP WORKBENCH" title="截片工作台" description="AI 自动识别哨声并截取完整回合，随点随看。" actions={matchId && <Link className="button" to={`/matches/${matchId}`}>本场档案</Link>} />
    <div className="workbench-selectors"><label>当前比赛<select value={matchId} onChange={e => setParams({ match_id: e.target.value })}><option value="" disabled>选择比赛</option>{matches.data?.items.map(match => <option key={match.id} value={match.id}>{match.match_date} · {match.home_team} vs {match.away_team}</option>)}</select></label><label>视频 / 音频素材<select value={selectedMedia?.id ?? ''} onChange={e => setParams({ match_id: matchId, media_id: e.target.value })}><option value="" disabled>选择素材</option>{playable.map(item => <option key={item.id} value={item.id}>{item.display_name}</option>)}</select></label></div>
    <Alert message={matches.error} retry={matches.reload} /><Alert message={media.error} retry={media.reload} />
    {matches.loading || media.loading ? <Loading /> : selectedMedia ? <Workspace key={selectedMedia.id} media={selectedMedia} /> : <Empty>本场暂无可播放素材。请在比赛档案中上传视频或音频。</Empty>}
  </>
}

function Workspace({ media }: { media: MediaFileOut }) {
  const video = useRef<HTMLVideoElement>(null)
  const [duration, setDuration] = useState(media.duration_sec ?? 0), [currentTime, setCurrentTime] = useState(0), [range, setRange] = useState<[number, number]>([0, Math.min(15, media.duration_sec ?? 15)])
  const [runId, setRunId] = useState('*'), [selectedId, setSelectedId] = useState<string>(), [checked, setChecked] = useState<string[]>([])
  const [memoryText, setMemoryText] = useState('')
  const [interruptedRun, setInterruptedRun] = useState<string>()
  const [targeted, setTargeted] = useState<TargetedSearchOut>()
  const [useVlm, setUseVlm] = useState(false)
  const [markingZone, setMarkingZone] = useState(false)
  const [tableZone, setTableZone] = useState<TableZone>()
  const [frameReady, setFrameReady] = useState(false)
  const [targetedOpen, setTargetedOpen] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('clips')
  const [candidateFilter, setCandidateFilter] = useState('all'), [reviewClip, setReviewClip] = useState<ClipOut>(), [lastCreatedClip, setLastCreatedClip] = useState<ClipOut>()
  const [sensitivity, setSensitivity] = useState<WhistleSensitivity>('balanced')
  const [activeRun, setActiveRun] = useState<string>(), [progress, setProgress] = useState<RunProgress>(), [processSummary, setProcessSummary] = useState<ProcessSummary | null>(null)
  const runStartedAt = useRef<number>(0)
  const [streamError, setStreamError] = useState(''), [playError, setPlayError] = useState(''), [notice, setNotice] = useState(''), [title, setTitle] = useState('')
  const [params, setParams] = useState<AnalysisInput>({ run_type: 'full', whistle_detector: 'auto', possession_detector: 'auto', sensitivity: 'balanced', params: { pre_roll_sec: 12, post_roll_sec: 8 } })
  const defaults = useResource(api.pipelineDefaults)
  const action = useAction(), runs = useResource(() => api.runs(media.id), [media.id]), detectors = useResource(api.detectors)
  const targetedBatch = targeted?.run.id === runId ? targeted : undefined
  const events = useResource(() => api.events(media.id, runId === '*' || targetedBatch ? {} : { run_id: runId }), [media.id, runId])
  const waveform = useResource(() => media.has_waveform ? api.waveform(media.id) : Promise.resolve(null), [media.id])
  const clips = useResource(() => api.clips(media.match_id), [media.match_id])
  const mediaClips = clips.data?.items.filter(clip => clip.media_id === media.id) ?? []
  const storedEvents = events.data?.items ?? []
  const candidates = targetedBatch
    ? targetedBatch.items.map(item => storedEvents.find(event => event.id === item.id) ?? item)
    : storedEvents.filter(event => runId === '*' || event.run_id === runId)
  const selected = candidates.find(event => event.id === selectedId)
  const vlmConfigured = defaults.data?.resolved.vlm_configured === true
  const [selectedStart, selectedEnd] = [selected?.suggested_start_sec, selected?.suggested_end_sec]
  useEffect(() => {
    if (selectedStart !== undefined && selectedEnd !== undefined) setRange([selectedStart, selectedEnd])
  }, [selectedStart, selectedEnd])
  const visibleCandidates = candidates.filter(event => candidateFilter === 'all' || (candidateFilter === 'pending' ? event.status === 'pending' : event.start_source === candidateFilter))
  const selectable = visibleCandidates.filter(event => event.status !== 'dismissed')
  const checkedIds = checked.filter(id => selectable.some(event => event.id === id))
  const unclippedCheckedIds = checkedIds.filter(id => {
    const event = selectable.find(item => item.id === id)
    return Boolean(event && !event.clip_id && event.status !== 'clipped')
  })
  const busyRun = activeRun || interruptedRun || progress?.status === 'running' || progress?.status === 'queued'

  useEffect(() => {
    const pending = runs.data?.items.find(run => run.status === 'running' || run.status === 'queued')
    if (pending && !activeRun && !interruptedRun) { setActiveRun(pending.id); setProgress({ status: pending.status, progress: pending.progress, message: '已连接检测任务', events_count: 0 }) }
  }, [runs.data])
  useEffect(() => {
    if (!activeRun) return
    return subscribeRun(activeRun, value => {
      setProgress(value)
      if (value.status === 'completed' || value.status === 'failed') {
        setChecked([])
        setActiveRun(undefined)
        events.reload()
        runs.reload()
        clips.reload()
        if (value.status === 'completed') {
          const elapsedMs = runStartedAt.current ? Date.now() - runStartedAt.current : undefined
          setProcessSummary({
            label: value.clips_count ? 'AI 识别与截片已完成' : 'AI 识别已完成',
            eventsCount: value.events_count,
            clipsCount: value.clips_count,
            elapsedMs,
            steps: [
              { title: '哨声识别', detail: `命中 ${value.events_count} 声哨声候选` },
              { title: '回合起止定界', detail: targetedBatch ? (useVlm && vlmConfigured ? '已按 VLM 语义理解精修起止点' : '已按视觉运动与记录台区域精修起止点') : '已自动定位球权起点与报号终点' },
              ...(value.clips_count !== undefined ? [{ title: '视频自动切片', detail: `已生成 ${value.clips_count} 个可复盘片段` }] : []),
            ],
          })
        }
        if (value.status === 'completed' && (value.clips_count ?? 0) > 0 && !targetedBatch) setInspectorTab('clips')
        if (value.status === 'failed') setStreamError(value.message || '检测失败，请查看任务信息。')
      }
    }, message => { setStreamError(message); setInterruptedRun(activeRun); setActiveRun(undefined) })
  }, [activeRun])
  useEffect(() => {
    const config = defaults.data
    if (config) setParams(current => ({ ...current, whistle_detector: config.whistle_detector,
      possession_detector: config.possession_detector, params: { pre_roll_sec: config.pre_roll_sec, post_roll_sec: config.post_roll_sec },
    }))
  }, [defaults.data])

  function seek(time: number, preview = false) {
    const value = Math.min(Math.max(0, time), duration)
    if (video.current) { video.current.currentTime = value; if (preview) void video.current.play().catch(() => setPlayError('播放未能开始，可使用播放器播放按钮重试。')) }
    setCurrentTime(value)
  }
  function locateWhistle(whistleSec: number) {
    seek(Math.max(0, whistleSec - 0.5), true)
  }
  function select(event: WhistleEventOut, atWhistle = false) {
    setSelectedId(event.id)
    setRange([event.suggested_start_sec, event.suggested_end_sec])
    setTitle('')
    setInspectorTab('candidates')
    seek(atWhistle ? event.whistle_time_sec : event.suggested_start_sec, true)
  }
  function searchNearby(windows: SearchWindow[]) {
    void action.run(async () => {
      const started = Date.now()
      const result = await api.targetedWhistleSearch(media.id, {
        windows,
        whistle_detector: defaults.data?.whistle_detector ?? 'auto',
        ...(sensitivity !== 'balanced' ? { sensitivity } : {}),
      })
      setTargeted(result)
      setRunId(result.run.id)
      setCandidateFilter('all')
      setSelectedId(undefined)
      setChecked([])
      setProgress(undefined)
      setProcessSummary({
        label: '按记忆时间找片完成',
        eventsCount: result.items.length,
        elapsedMs: Date.now() - started,
        steps: [
          { title: '记忆区间合并', detail: `合并为 ${result.searched_windows.length} 段局部搜索窗口` },
          { title: '秒级局部搜哨', detail: `共命中 ${result.items.length} 声候选，已自动切换至右侧「哨声候选」` },
        ],
      })
      setNotice('')
      setLastCreatedClip(undefined)
      setInspectorTab('candidates')
      runs.reload()
    })
  }
  function refineSelection() {
    void action.run(async () => {
      const run = await api.refineBoundaries(media.id, {
        event_ids: checkedIds,
        possession_detector: defaults.data?.possession_detector ?? 'auto',
        reporting_end_detector: defaults.data?.reporting_end_detector ?? 'auto',
        use_vlm: useVlm && vlmConfigured,
        ...(tableZone ? { table_zone: tableZone } : {}),
        pre_roll_sec: defaults.data?.pre_roll_sec ?? 12,
        post_roll_sec: defaults.data?.post_roll_sec ?? 8,
        auto_clip: true,
      })
      if (!selectedId || !checkedIds.includes(selectedId)) {
        const first = candidates.find(event => event.id === checkedIds[0])
        if (first) {
          setSelectedId(first.id)
          setTitle('')
        }
      }
      setNotice('')
      setMarkingZone(false)
      trackRun(run)
    })
  }
  function trackRun(run: Awaited<ReturnType<typeof api.run>>) {
    runStartedAt.current = Date.now()
    setProcessSummary(null)
    setActiveRun(run.id)
    setInterruptedRun(undefined)
    setStreamError('')
    setProgress({ status: run.status, progress: run.progress, message: '任务已提交', events_count: 0 })
    runs.reload()
  }
  function runAutoClipAll() {
    void action.run(async () => {
      setLastCreatedClip(undefined)
      await submitAnalysis('auto')
    })
  }
  async function mark() {
    if (!(duration > 0)) { setPlayError('请等待媒体时长加载后再标哨。'); return }
    await action.run(async () => {
      const time = video.current?.currentTime ?? currentTime
      const [start, end] = clampRange(time - params.params.pre_roll_sec, time + Math.max(0.1, params.params.post_roll_sec), duration)
      const event = await api.markWhistle(media.id, { whistle_time_sec: time, suggested_start_sec: start, suggested_end_sec: end, end_offset_sec: params.params.post_roll_sec })
      setRunId('*'); setRange([start, end]); setSelectedId(event.id); setInspectorTab('candidates'); events.reload(); setNotice(`已在 ${timeLabel(time)} 人工标哨。`)
    })
  }
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if ((event.target instanceof Element && event.target.closest('input, textarea, select, button, a, [contenteditable="true"], dialog')) || event.ctrlKey || event.altKey || event.metaKey) return
      if (event.code === 'Space') { event.preventDefault(); if (video.current?.paused) void video.current.play().catch(() => setPlayError('无法播放当前素材。')); else video.current?.pause() }
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); seek((video.current?.currentTime ?? currentTime) + (event.key === 'ArrowLeft' ? -0.5 : 0.5)) }
      if (event.key.toLowerCase() === 'i' && !event.repeat && duration > 0) {
        event.preventDefault()
        const t = video.current?.currentTime ?? currentTime
        setRange(current => clampRange(t, Math.max(t + 0.5, current[1]), duration))
      }
      if (event.key.toLowerCase() === 'o' && !event.repeat && duration > 0) {
        event.preventDefault()
        const t = video.current?.currentTime ?? currentTime
        setRange(current => clampRange(Math.min(current[0], Math.max(0, t - 0.5)), t, duration))
      }
      if (event.key.toLowerCase() === 'm' && !event.repeat && !action.busy && !busyRun) { event.preventDefault(); void mark() }
    }
    window.addEventListener('keydown', keydown); return () => window.removeEventListener('keydown', keydown)
  }, [duration, currentTime, params, action.busy, busyRun])
  async function saveSelected(status?: 'confirmed' | 'dismissed') {
    if (!selected) return
    await api.updateEvent(selected.id, { suggested_start_sec: range[0], suggested_end_sec: range[1], ...(status ? { status } : {}) })
    events.reload()
  }
  async function submitAnalysis(mode: string | null | undefined) {
    if (mode === 'save') {
      if (!defaults.data) return
      const { resolved: _resolved, ...config } = await api.pipelineDefaults()
      await api.savePipelineDefaults({
        ...config, ...params.params,
        whistle_detector: params.whistle_detector, possession_detector: params.possession_detector,
      })
      setNotice('已保存默认流水线配置。')
      return
    }
    const run = await api.startRun(media.id, { ...params, auto_clip: mode === 'auto' })
    setRunId(run.id)
    setChecked([])
    setSelectedId(undefined)
    trackRun(run)
  }

  return <>
    <section className="panel workbench-control-bar" aria-label="AI 截片控制台">
      <div className="workbench-control-head">
        <div className="workbench-control-actions">
          <button type="button" className="primary" disabled={action.busy || Boolean(busyRun)} onClick={runAutoClipAll}>
            <WandSparkles size={16} />{busyRun ? 'AI 正在识别并截片…' : '一键 AI 自动识别并截片'}
          </button>
          <button type="button" aria-expanded={targetedOpen} onClick={() => setTargetedOpen(open => !open)}>
            <Search size={15} />{targetedOpen ? '收起记忆找片' : '按记忆时间找片'}
          </button>
          <button type="button" aria-expanded={advancedOpen} onClick={() => setAdvancedOpen(open => !open)}>
            <SlidersHorizontal size={15} />{advancedOpen ? '收起高级设置' : '高级设置'}
          </button>
        </div>
        <span className="muted text-sm">默认自动识别全片哨声与回合边界，生成右侧可复盘片段。</span>
      </div>

      <Alert message={action.error} />
      <Alert message={streamError} retry={interruptedRun ? () => {
        void action.run(async () => {
          const run = await api.run(interruptedRun)
          if (run.status === 'completed' || run.status === 'failed') {
            setInterruptedRun(undefined)
            setChecked([])
            setStreamError(run.error_message)
            setProgress(undefined)
            events.reload()
            runs.reload()
            clips.reload()
            if (run.status === 'completed' && mediaClips.length > 0) setInspectorTab('clips')
            setNotice(run.status === 'completed' ? '任务已完成，右侧片段已刷新。' : '检测任务失败。')
          } else trackRun(run)
        })
      } : undefined} />
      {progress && <div className="run-progress" role="status"><span>{progress.message} · {Math.round(progress.progress * 100)}% · {progress.events_count} 个事件{progress.clips_count !== undefined && ` · 已生成 ${progress.clips_count} 个片段`}</span><progress value={progress.progress} max={1} /></div>}
      {processSummary && !busyRun && <ProcessBar summary={processSummary} />}
      {notice && <p className="notice flex flex-wrap items-center gap-2" role="status"><span>{notice}</span>{lastCreatedClip && <button type="button" onClick={() => setReviewClip(lastCreatedClip)}>立即打开复盘</button>}</p>}

      {targetedOpen && <div className="workbench-subpanel">
        <TargetedSearch defaultRadius={defaults.data?.targeted_window_radius_sec ?? 90} duration={duration}
          text={memoryText} setText={setMemoryText} busy={action.busy || Boolean(busyRun)} sensitivity={sensitivity} onSensitivityChange={setSensitivity} onSearch={searchNearby}>
          {targetedBatch && <p className="mt-3" role="status">定向搜索命中 {targetedBatch.items.length} 声哨声 · {targetedBatch.searched_windows.length} 段搜索区间。请在右侧「哨声候选」中试听并勾选。</p>}
          <div className="mt-3 flex flex-wrap items-end gap-2">
            <button type="button" disabled={!duration || Boolean(busyRun) || action.busy} onClick={() => {
              const time = Math.min(duration, Math.max(0, video.current?.currentTime ?? currentTime))
              setMemoryText(current => [current.trimEnd(), String(Math.floor(time * 1000) / 1000)].filter(Boolean).join('\n'))
            }}>+ 将当前播放时间加入记忆点</button>
            {media.media_type === 'video' && <>
              <button type="button" aria-pressed={markingZone} disabled={!frameReady || Boolean(busyRun) || action.busy} onClick={() => {
                if (!markingZone) video.current?.pause()
                setMarkingZone(value => !value)
              }}>标定记录台区域</button>
              <button type="button" disabled={!tableZone || Boolean(busyRun) || action.busy} onClick={() => { setTableZone(undefined); setMarkingZone(false) }}>清除记录台区域</button>
              {markingZone && <span className="muted">在下方录像画面上拖动框选。</span>}
              {tableZone && <span className="muted">已框选记录台</span>}
            </>}
            <label>双向定界引擎<select value={useVlm && vlmConfigured ? 'vlm' : 'local'} disabled={Boolean(busyRun) || action.busy}
              onChange={event => setUseVlm(event.target.value === 'vlm')}>
              <option value="local">本机离线视觉引擎</option><option value="vlm" disabled={!vlmConfigured}>VLM 语义理解引擎</option>
            </select></label>
            <button type="button" className="primary" disabled={!targetedBatch || !checkedIds.length || action.busy || Boolean(busyRun) || events.loading}
              onClick={refineSelection}>对选中哨声跑 AI 双向定界并截片 ({checkedIds.length})</button>
          </div>
          {useVlm && vlmConfigured && <p className="muted mt-2">已启用云端视觉理解辅助定界。</p>}
        </TargetedSearch>
      </div>}

      {advancedOpen && <div className="workbench-subpanel" aria-label="高级设置">
        <div className="section-heading"><div><h3>高级识别参数与默认配置</h3><p className="muted">日常使用保持自动即可，如有特殊镜头或哨声漏检可在此微调。</p></div><button type="button" onClick={() => { runs.reload(); detectors.reload() }}>刷新任务状态</button></div>
        <form className="detection-form mt-3" onSubmit={event => {
          event.preventDefault()
          const mode = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value')
          void action.run(() => submitAnalysis(mode))
        }}>
          <label>检测类型<select value={params.run_type} onChange={e => setParams({ ...params, run_type: e.target.value as AnalysisInput['run_type'] })}><option value="full">哨声 + 起点</option><option value="whistle">仅哨声</option><option value="possession">仅起点</option></select></label>
          <label>哨声检测器<select required value={params.whistle_detector} onChange={e => setParams({ ...params, whistle_detector: e.target.value })}><option value="auto">自动选择</option>{detectors.data?.whistle.map(d => <option key={d.name} value={d.name}>{d.description || d.name}</option>)}</select></label>
          <label>整场灵敏度<select value={params.sensitivity ?? 'balanced'} onChange={e => setParams({ ...params, sensitivity: e.target.value as WhistleSensitivity })}>{(Object.entries(sensitivityLabels) as [WhistleSensitivity, string][]).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          <label>起点检测器<select required value={params.possession_detector} onChange={e => setParams({ ...params, possession_detector: e.target.value })}><option value="auto">自动选择</option>{detectors.data?.possession.map(d => <option key={d.name} value={d.name}>{d.description || d.name}</option>)}</select></label>
          <label>前滚（秒）<input required type="number" min={0} step="any" value={params.params.pre_roll_sec} onChange={e => setParams({ ...params, params: { ...params.params, pre_roll_sec: Number(e.target.value) } })} /></label>
          <label>后滚（秒）<input required type="number" min={0} step="any" value={params.params.post_roll_sec} onChange={e => setParams({ ...params, params: { ...params.params, post_roll_sec: Number(e.target.value) } })} /></label>
          <button className="primary" type="submit" disabled={action.busy || !!busyRun || !detectors.data?.whistle.length || !detectors.data?.possession.length}><WandSparkles size={16} />{busyRun ? '检测进行中' : '开始检测'}</button>
          <button type="submit" value="auto" disabled={action.busy || !!busyRun || !detectors.data}>分析并自动截片</button>
          <button type="submit" value="save" disabled={action.busy || defaults.loading || !defaults.data}>设为默认配置</button>
        </form>
        <Alert message={defaults.error} retry={defaults.reload} /><Alert message={detectors.error} retry={detectors.reload} />
        {runs.data?.items.some(run => run.status === 'failed') && <Alert message={runs.data.items.filter(run => run.status === 'failed').map(run => `${run.id}: ${run.error_message || '检测失败'}`).join('；')} />}
      </div>}
    </section>

    <div className="workbench-grid"><div className="workspace-main">
      <section className="player-panel"><div className="player-top"><span><span className="live-square" />{media.camera_label || '素材播放器'} / {media.period_label || '完整素材'}</span><span>原始素材</span></div>
        <ProVideoPlayer videoRef={video} overlay={media.media_type === 'video' && (markingZone || tableZone) ? <TableZonePicker videoRef={video} enabled={markingZone} value={tableZone} onChange={box => { setTableZone(box); setMarkingZone(false) }} /> : undefined} fps={media.fps} segment={range} src={mediaURL(media)} poster="/court.svg" onTimeUpdate={e => setCurrentTime(e.currentTarget.currentTime)} onLoadedMetadata={e => { const loadedDuration = e.currentTarget.duration; setFrameReady(e.currentTarget.videoWidth > 0); if (Number.isFinite(loadedDuration)) { setDuration(loadedDuration); setRange(current => clampRange(current[0], current[1], loadedDuration)) } }} onError={() => setPlayError('当前媒体无法播放，请检查文件格式或媒体流服务。')} />
        <div className="player-bottom"><span>{timeLabel(currentTime)} <span className="muted">/ {timeLabel(duration)}</span></span><span><kbd>空格</kbd> 播放 / 暂停 <kbd>← →</kbd> 0.5s <kbd>I</kbd>/<kbd>O</kbd> 设入/出点 <kbd>M</kbd> 标哨</span></div>
      </section>
      <Alert message={playError} /><Alert message={waveform.error} retry={waveform.reload} />
      <WaveformTimeline waveform={waveform.data ?? null} duration={duration} events={candidates} currentTime={currentTime} selectedId={selectedId} start={range[0]} end={range[1]} onSeek={seek} onSelect={event => select(event, Boolean(targetedBatch))} onRangeChange={(start, end) => setRange([start, end])} />
      <TeamTimeline evidence={selected?.evidence} />
      <section className="panel trim-panel"><div className="section-heading"><h2><Scissors size={18} />{selected ? '候选区间微调' : '手动区间截片'}</h2>{!selected && <span className="badge source-manual">人工区间</span>}</div>
        {selected && <div className="mb-3" aria-label="事件定界详情"><BoundaryEvidence event={selected} /></div>}
        <div className="trim-inputs"><label>起点（秒）<input type="number" step={0.1} min={0} max={Math.max(0, range[1] - 0.1)} value={Number(range[0].toFixed(2))} onChange={e => setRange(clampRange(Math.min(Number(e.target.value), range[1] - 0.1), range[1], duration))} /></label><label>终点（秒）<input type="number" step={0.1} min={range[0] + 0.1} max={duration} value={Number(range[1].toFixed(2))} onChange={e => setRange(clampRange(range[0], Number(e.target.value), duration))} /></label><div className="duration-value">{(range[1] - range[0]).toFixed(1)}<small>秒片段</small></div></div>
        <label>片段标题<input value={title} onChange={e => setTitle(e.target.value)} placeholder={selected ? `哨声 ${timeLabel(selected.whistle_time_sec)}` : '例如：Q2 掩护犯规'} /></label>
        <div className="trim-actions"><button onClick={() => seek(range[0], true)} disabled={!duration}><Play size={15} />起点预播</button>{selected && <button type="button" onClick={() => locateWhistle(selected.whistle_time_sec)} disabled={!duration}><Volume2 size={15} />定位哨声</button>}<button disabled={action.busy || Boolean(busyRun) || !duration} onClick={() => void mark()}><Flag size={15} />当前位置标哨</button>{selected ? <><button disabled={action.busy || Boolean(busyRun) || selected.status === 'clipped' || selected.status === 'dismissed'} onClick={() => void action.run(async () => { await saveSelected('confirmed'); setNotice('已保存区间并确认候选。') })}><Check size={16} />保存并确认</button><button onClick={() => { setSelectedId(undefined); setTitle('') }}>改用手动区间</button></> : null}
          <button className="primary" disabled={action.busy || Boolean(busyRun) || duration <= 0 || range[1] <= range[0] || !!selected?.clip_id || selected?.status === 'dismissed'} onClick={() => void action.run(async () => {
            if (selected && (range[0] !== selected.suggested_start_sec || range[1] !== selected.suggested_end_sec)) await saveSelected()
            const clip = await api.createClip({ match_id: media.match_id, media_id: media.id, whistle_event_id: selected?.id ?? null, title: title.trim() || (selected ? `哨声 ${timeLabel(selected.whistle_time_sec)}` : '手动区间'), start_sec: range[0], end_sec: range[1] })
            setLastCreatedClip(clip)
            setInspectorTab('clips')
            setNotice(clip.status === 'ready' ? '片段已生成，可在右侧播放与复盘。' : '截片请求已提交，可在右侧查看生成状态。'); events.reload(); clips.reload()
          })}><Clapperboard size={16} />生成片段</button>
        </div>
      </section>
    </div>

    <aside className="candidate-panel panel">
      <div className="inspector-tabs" role="tablist" aria-label="右侧工作台面板">
        <button type="button" role="tab" aria-selected={inspectorTab === 'clips'} className={`inspector-tab ${inspectorTab === 'clips' ? 'active' : ''}`} onClick={() => setInspectorTab('clips')}>
          已生成片段 <span className="count">{mediaClips.length}</span>
        </button>
        <button type="button" role="tab" aria-selected={inspectorTab === 'candidates'} className={`inspector-tab ${inspectorTab === 'candidates' ? 'active' : ''}`} onClick={() => setInspectorTab('candidates')}>
          哨声候选 <span className="count">{candidates.length}</span>
        </button>
        <button className="icon-button" aria-label="刷新候选与片段" onClick={() => { events.reload(); runs.reload(); clips.reload() }}><RefreshCw size={16} /></button>
      </div>

      {inspectorTab === 'clips' ? <div role="tabpanel" aria-label="已生成片段">
        <Alert message={clips.error} retry={clips.reload} />
        <div className="candidate-list">
          {clips.loading ? <Loading /> : mediaClips.length ? mediaClips.map(clip => <div className="clip-row" key={clip.id}>
            <ClipThumbnail clip={clip} />
            <div className="grow min-w-0">
              <strong className="break-words">{clip.title || '未命名片段'}</strong>
              {clip.filename && <p className="muted break-all text-xs">{clip.filename}</p>}
              <p className="muted">{timeLabel(clip.start_sec)} – {timeLabel(clip.end_sec)} · {clip.status === 'ready' ? '片段就绪' : clip.status === 'failed' ? '生成失败' : '生成中'}</p>
            </div>
            <button onClick={() => setReviewClip(clip)}>播放与复盘</button>
            {clip.status === 'ready' && <a className="icon-button" href={clipDownloadURL(clip)} download={clip.filename || `${clip.title || clip.id}.mp4`} aria-label={`下载片段 ${clip.filename || clip.title}`} title="下载片段"><Download size={16} /></a>}
          </div>) : <Empty>还没有片段。点击上方「一键 AI 自动识别并截片」即可自动生成。</Empty>}
        </div>
      </div> : <div role="tabpanel" aria-label="哨声候选">
        <label>检测批次<select disabled={action.busy || Boolean(busyRun)} value={runId} onChange={e => { setRunId(e.target.value); setSelectedId(undefined); setChecked([]) }}><option value="*">全部批次与人工事件</option>{runs.data?.items.map(run => <option key={run.id} value={run.id}>{run.id.slice(-8)} · {run.detector_name} · {run.status}</option>)}</select></label>
        <label className="mt-2">筛选<select aria-label="候选筛选" value={candidateFilter} onChange={e => { setCandidateFilter(e.target.value); setChecked([]) }}><option value="all">全部</option><option value="ai_possession">仅 AI 识别起点</option><option value="fallback">仅默认提前截取</option><option value="pending">待确认</option></select></label>
        <div className="batch-toolbar">
          <label className="check-label"><input type="checkbox" aria-label="全选待处理候选" disabled={!selectable.length || action.busy || Boolean(busyRun) || events.loading} checked={selectable.length > 0 && checkedIds.length === selectable.length} onChange={e => setChecked(e.target.checked ? selectable.map(e => e.id) : [])} />{selectable.length > 0 && checkedIds.length === selectable.length ? '取消全选' : '全选候选'}</label>
          <div className="flex flex-wrap gap-1.5">
            <button disabled={action.busy || Boolean(busyRun) || events.loading || !unclippedCheckedIds.length} onClick={() => void action.run(async () => { const result = await api.batchClips(media.id, unclippedCheckedIds); setChecked([]); events.reload(); clips.reload(); setNotice(`已提交批量截片，排队 ${result.queued_count} 条，可在「已生成片段」查看。`) })}>批量生成 ({unclippedCheckedIds.length})</button>
            <button type="button" disabled={action.busy || Boolean(busyRun) || events.loading || checkedIds.length < 2} onClick={() => void action.run(async () => {
              const clip = await api.mergeClips(media.id, checkedIds)
              setChecked([])
              setLastCreatedClip(clip)
              events.reload(); clips.reload()
              setInspectorTab('clips')
              setNotice(`已将 ${checkedIds.length} 声连续哨声合并为 1 个片段。`)
            })}><Layers size={14} />合并为 1 片</button>
            <button type="button" disabled={action.busy || Boolean(busyRun) || events.loading || !checkedIds.length} onClick={() => void action.run(async () => {
              const result = await api.batchDismissEvents(checkedIds)
              setChecked([])
              events.reload(); clips.reload()
              setNotice(`已标记 ${result.dismissed_count} 条误报${result.deleted_clips_count ? `，并自动清理 ${result.deleted_clips_count} 个对应片段` : ''}（已纳入下次模型微调难负样本）。`)
            })}><X size={14} />标误报并删片 ({checkedIds.length})</button>
          </div>
        </div>
        <Alert message={events.error} retry={events.reload} /><Alert message={runs.error} retry={runs.reload} />
        <div className="candidate-list">{events.loading ? <Loading /> : visibleCandidates.length ? visibleCandidates.map((event, index) => <div key={event.id} className={`candidate ${selectedId === event.id ? 'selected' : ''} ${event.status === 'dismissed' ? 'dismissed' : ''}`} onClick={() => select(event, Boolean(targetedBatch))}><div className="candidate-line"><input type="checkbox" aria-label={`勾选哨声 ${timeLabel(event.whistle_time_sec)}`} disabled={action.busy || Boolean(busyRun) || event.status === 'dismissed'} checked={checkedIds.includes(event.id)} onClick={e => e.stopPropagation()} onChange={e => setChecked(ids => e.target.checked ? [...ids, event.id] : ids.filter(id => id !== event.id))} /><button type="button" className="candidate-select" onClick={e => { e.stopPropagation(); select(event, Boolean(targetedBatch)) }}><span className="candidate-index">{String(index + 1).padStart(2, '0')}</span><strong>{timeLabel(event.whistle_time_sec)}</strong><span className="muted">{event.confidence == null ? '人工' : `${Math.round(event.confidence * 100)}%`}</span></button></div>
          {typeof event.evidence.memory_label === 'string' && event.evidence.memory_label && <p className="my-1 break-words">{event.evidence.memory_label}</p>}
          <BoundaryEvidence event={event} /><div className="candidate-details"><span>{event.status === 'clipped' ? '已截片' : event.status === 'confirmed' ? '已确认' : event.status === 'dismissed' ? '已忽略' : '待确认'}</span></div><p className="muted">{timeLabel(event.suggested_start_sec)} – {timeLabel(event.suggested_end_sec)} · {event.run_id?.slice(-8) ?? '人工事件'}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <button type="button" className="dismiss-button" disabled={!duration} onClick={e => { e.stopPropagation(); setSelectedId(event.id); setRange([event.suggested_start_sec, event.suggested_end_sec]); locateWhistle(event.whistle_time_sec) }}><Volume2 size={13} />定位哨声</button>
            {event.status !== 'dismissed' && <button type="button" className="dismiss-button" disabled={action.busy || Boolean(busyRun)} onClick={e => { e.stopPropagation(); void action.run(async () => { await api.updateEvent(event.id, { status: 'dismissed' }); setChecked(ids => ids.filter(id => id !== event.id)); events.reload(); clips.reload(); setNotice('已标记为误报，关联片段已自动清理。') }) }}><X size={13} />忽略误报</button>}
          </div>
        </div>) : <Empty>暂无哨声候选。可点击上方「一键 AI 自动识别并截片」或手动标哨。</Empty>}</div>
      </div>}
    </aside></div>
    {reviewClip && <ReviewDrawer clip={reviewClip} onClose={() => setReviewClip(undefined)} onSaved={clips.reload} />}
  </>
}
