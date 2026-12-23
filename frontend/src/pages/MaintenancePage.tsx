import { useState } from 'react'
import { api, isMockMode, setMockMode, useMockMode, whistleDatasetExportURL } from '../api'
import { modelSlots, type FullBackupResult, type ModelSlot, type OrphanReport } from '../types/api'
import { Alert, ConfirmDialog, CopyPathButton, Loading, Modal, PageHeading, useAction, useResource } from '../components/ui'

function bytes(value: number) {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MiB`
  return `${(value / 1024 ** 3).toFixed(1)} GiB`
}

export default function MaintenancePage() {
  const mock = useMockMode()
  const storage = useResource(api.storageSummary)
  const summary = storage.data
  return <>
    <PageHeading eyebrow="MAINTENANCE" title="系统维护" description="查看存储占用，备份比赛资料并管理检测模型。" />
    {mock && <p className="notice">维护操作在 Mock 中模拟，文件和模型只更新当前页面的数据。</p>}
    <div className="grid gap-5">
      <section className="panel"><h2>数据存储概览</h2>
        <Alert message={storage.error} retry={storage.reload} />{storage.loading && <Loading />}
        {summary && <>
          <div className="grid gap-1 mb-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="muted break-all">比赛数据目录：{summary.files_dir || `${summary.data_dir}/files`} · 文件总计 {bytes(summary.total_files_bytes)}</span>
              <CopyPathButton value={summary.files_dir || `${summary.data_dir}/files`} label="复制比赛数据目录" />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="muted break-all">数据库与日志目录：{summary.data_dir}</span>
              <CopyPathButton value={summary.data_dir} label="复制数据库目录" />
            </div>
          </div>
          <dl className="maintenance-stats">{[['数据库', summary.db_size_bytes], ['原片与素材', summary.categories.matches], ['切片', summary.categories.clips], ['导出', summary.categories.exports]].map(([label, size]) =>
            <div key={label}><dt>{label}</dt><dd>{bytes(Number(size))}</dd></div>)}</dl>
          <h3>比赛占用排行</h3>
          {summary.matches.length ? <ol className="maintenance-list">{[...summary.matches].sort((a, b) => b.total_bytes - a.total_bytes).map(match =>
            <li key={match.match_id}><strong>{match.home_team} vs {match.away_team} · {bytes(match.total_bytes)}</strong>
              <p className="muted">{match.match_date} · {match.event_name} · 素材 {bytes(match.media_bytes)} · 切片 {bytes(match.clip_bytes)}</p>
              {match.storage_folder && <p className="muted break-all">文件夹：{match.storage_folder}</p>}
            </li>)}</ol> : <p className="muted">暂无比赛存储记录。</p>}
        </>}
      </section>
      <VlmSettings />
      <div className="detail-grid"><BackupPanel /><OrphanPanel onClean={storage.reload} /></div>
      <div className="detail-grid"><ModelsPanel /><WhistleDatasetPanel /></div>
      <LegacyPanel onImport={storage.reload} />
      <section className="panel">
        <div className="section-heading">
          <div><h2>开发者与联调选项</h2><p className="muted">日常复盘请保持关闭。开启 Mock 模式后将使用浏览器内存中的合成演示数据，不会写入本地数据库。</p></div>
          <label className="mode-switch"><input type="checkbox" role="switch" checked={mock} onChange={e => setMockMode(e.target.checked)} /><span>Mock 模式</span></label>
        </div>
      </section>
    </div>
  </>
}

function VlmSettings() {
  const config = useResource(api.pipelineDefaults)
  const action = useAction()
  const [saved, setSaved] = useState('')
  const [updated, setUpdated] = useState<Awaited<ReturnType<typeof api.pipelineDefaults>>>()
  const current = updated ?? config.data
  const configured = current?.resolved.vlm_configured === true
  return <section className="panel">
    <h2>VLM 端点设置</h2>
    <p role="status" className={`vlm-state mt-2 ${configured ? 'ready' : ''}`}>
      VLM_API_KEY · {current ? configured ? '配置就绪' : '配置未就绪' : '状态未知'}
    </p>
    <p className="muted mb-3">就绪状态由后端根据 VLM_API_KEY、端点与模型共同判定。端点和模型留空时使用服务端的 VLM_BASE_URL 和 VLM_MODEL。</p>
    {isMockMode() && <p className="muted mb-3">Mock 使用模拟就绪状态。</p>}
    <Alert message={config.error} retry={config.reload} />
    {config.loading && <Loading />}
    {current && <form onSubmit={event => {
      event.preventDefault()
      const form = new FormData(event.currentTarget)
      setSaved('')
      void action.run(async () => {
        const { resolved: _resolved, ...latest } = await api.pipelineDefaults()
        const vlm_base_url = String(form.get('vlm_base_url') ?? '').trim()
        const vlm_model = String(form.get('vlm_model') ?? '').trim()
        setUpdated(await api.savePipelineDefaults({ ...latest, vlm_base_url, vlm_model }))
        setSaved('已保存 VLM 端点设置。')
      })
    }}>
      <div className="form-grid">
        <label>VLM 端点 URL<input name="vlm_base_url" type="url" defaultValue={current.vlm_base_url} placeholder="https://example.com/v1" disabled={action.busy} /></label>
        <label>VLM 模型<input name="vlm_model" defaultValue={current.vlm_model} disabled={action.busy} /></label>
      </div>
      <button className="primary" disabled={action.busy}>保存 VLM 设置</button>
      <Alert message={action.error} />
      {saved && <p className="notice" role="status">{saved}</p>}
    </form>}
  </section>
}

function BackupPanel() {
  const [target, setTarget] = useState('')
  const [includeFiles, setIncludeFiles] = useState(true)
  const [result, setResult] = useState<FullBackupResult>()
  const action = useAction()
  return <section className="panel"><h2>完整备份</h2>
    <form className="mt-4" onSubmit={event => {
      event.preventDefault()
      setResult(undefined)
      void action.run(async () => setResult(await api.backupFull(target.trim(), includeFiles)))
    }}>
      <label>备份目标空目录<input required value={target} onChange={event => setTarget(event.target.value)} placeholder="D:/backups/比赛复盘" /></label>
      <label className="check-label"><input type="checkbox" checked={includeFiles} onChange={event => setIncludeFiles(event.target.checked)} />包含文件（含视频）</label>
      <button className="primary" disabled={!target.trim() || action.busy}>创建完整备份</button>
    </form>
    <Alert message={action.error} />
    {result && <div className="notice break-all" role="status">
      <p>{result.target_dir}</p><p>完整性 {result.integrity} · {result.files_copied} 个文件 · {bytes(result.total_bytes)}</p><p>数据库 SHA-256 {result.db_sha256}</p>
    </div>}
  </section>
}

function OrphanPanel({ onClean }: { onClean: () => void }) {
  const [preview, setPreview] = useState<OrphanReport>()
  const [confirm, setConfirm] = useState(false)
  const [result, setResult] = useState('')
  const action = useAction()
  return <section className="panel"><h2>孤儿文件体检</h2>
    <p className="muted mb-3">先检查未被资料库引用的文件，再确认清理。</p>
    <button disabled={action.busy} onClick={() => {
      setPreview(undefined)
      setResult('')
      void action.run(async () => setPreview(await api.orphans()))
    }}>预览孤儿文件</button>
    {preview && <div className="mt-3">
      <p role="status">{preview.items.length} 个文件，可释放 {bytes(preview.total_bytes)}</p>
      <ul className="maintenance-list">{preview.items.map(item => <li className="break-all" key={item.relative_path}>{item.relative_path} · {bytes(item.size_bytes)}</li>)}</ul>
      <button className="danger" disabled={!preview.items.length || action.busy} onClick={() => setConfirm(true)}>清理预览中的文件</button>
    </div>}
    {result && <p className="notice" role="status">{result}</p>}
    {!confirm && <Alert message={action.error} />}
    {confirm && preview && <ConfirmDialog title="确认清理孤儿文件" description={`清理本次预览中的 ${preview.items.length} 个文件。服务端会再次检查引用关系。`}
      busy={action.busy} error={action.error} onCancel={() => setConfirm(false)} onConfirm={() => void action.run(async () => {
        const cleaned = await api.cleanOrphans(preview.items.map(item => item.relative_path))
        setConfirm(false)
        setPreview(undefined)
        setResult(`已清理 ${cleaned.deleted_count} 个文件，释放 ${bytes(cleaned.freed_bytes)}`)
        onClean()
      })} />}
  </section>
}

function ModelsPanel() {
  const resource = useResource(api.models), action = useAction()
  const [slot, setSlot] = useState<ModelSlot>(modelSlots[0])
  const [notice, setNotice] = useState('')
  return <section className="panel"><h2>AI 模型状态</h2>
    <Alert message={resource.error} retry={resource.reload} />
    {resource.loading && <Loading />}
    <ul className="maintenance-list">{modelSlots.map(name => {
      const model = resource.data?.items?.find(item => item.slot === name)
      return <li key={name}><strong>{name}</strong> · {model ? model.installed ? '已安装' : '未安装' : '状态未知'}
        {model?.installed && <p className="muted break-all">{bytes(model.size_bytes)} · {model.has_meta ? '有配套元数据' : '无配套元数据'}{model.sha256 && ` · SHA-256 ${model.sha256}`}</p>}
      </li>
    })}</ul>
    <form className="mt-4" onSubmit={event => {
      event.preventDefault()
      const form = event.currentTarget
      const values = new FormData(form)
      const model = values.get('model_file'), meta = values.get('meta_file')
      setNotice('')
      void action.run(async () => {
        if (!(model instanceof File) || !model.size || !/\.onnx$/i.test(model.name)) throw new Error('请选择非空 .onnx 文件')
        const sidecar = meta instanceof File && meta.name ? meta : undefined
        if (sidecar && !/\.meta\.json$/i.test(sidecar.name)) throw new Error('请选择 .meta.json 元数据文件')
        await api.uploadModel(slot, model, sidecar)
        form.reset()
        setSlot(modelSlots[0])
        setNotice(`${slot} 上传完成`)
        resource.reload()
      })
    }}>
      <label>模型槽位<select value={slot} onChange={event => setSlot(event.target.value as ModelSlot)}>{modelSlots.map(name => <option key={name}>{name}</option>)}</select></label>
      <label>ONNX 文件<input name="model_file" type="file" accept=".onnx" required /></label>
      <label>模型元数据（可选）<input name="meta_file" type="file" accept=".meta.json" /></label>
      <button className="primary" disabled={action.busy}>上传并安装</button>
    </form>
    <Alert message={action.error} />{notice && <p className="notice" role="status">{notice}</p>}
  </section>
}

function WhistleDatasetPanel() {
  const preview = useResource(api.whistleDatasetPreview)
  const [notice, setNotice] = useState('')
  const data = preview.data
  const ready = Boolean(data && data.eligible_media_count > 0)
  return <section className="panel">
    <div className="section-heading">
      <div><h2>哨声模型自进化（导出微调包）</h2><p className="muted">自动汇总日常复盘中已确认/补标的哨声与已忽略的误报，打包成 16kHz 轻量训练集供 3090 持续微调。</p></div>
      <button type="button" onClick={preview.reload} disabled={preview.loading}>刷新统计</button>
    </div>
    <Alert message={preview.error} retry={preview.reload} />
    {preview.loading && !data && <Loading />}
    {data && <>
      <dl className="maintenance-stats mt-3">
        <div><dt>可导出场次</dt><dd>{data.eligible_match_count} 场</dd></div>
        <div><dt>有效素材</dt><dd>{data.eligible_media_count} 份</dd></div>
        <div><dt>正样本哨声</dt><dd>{data.total_positive_whistles} 声</dd></div>
        <div><dt>难负样本（已忽略）</dt><dd>{data.total_hard_negatives} 条</dd></div>
      </dl>
      {data.skipped_missing_media_count > 0 && <p className="muted mt-2">另有 {data.skipped_missing_media_count} 份直连原片当前不在原路径，导出时已自动跳过。</p>}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {ready ? <a className="button primary" href={whistleDatasetExportURL()} download onClick={e => {
          if (isMockMode()) { e.preventDefault(); setNotice('Mock 模式不生成真实 WAV 压缩包，请关闭 Mock 后导出。') }
        }}>一键导出 3090 微调数据包 (.zip)</a> : <button type="button" className="primary" disabled>暂无可导出的已确认哨声</button>}
      </div>
      {data.items.length > 0 && <details className="mt-3"><summary>查看纳入导出的素材清单（{data.items.length} 份）</summary>
        <ul className="maintenance-list mt-2">{data.items.map(item => <li key={item.media_id}>
          <strong>{item.display_name}</strong>
          <p className="muted">{item.match_label} · 正样本 {item.positive_count} 声 · 难负样本 {item.hard_negative_count} 条</p>
        </li>)}</ul>
      </details>}
    </>}
    {notice && <p className="notice mt-3" role="status">{notice}</p>}
  </section>
}

const legacyLabels: Record<string, string> = { matches: '比赛', referees: '裁判', media: '素材', skipped: '跳过', dry_run: '预演' }
function LegacyPanel({ onImport }: { onImport: () => void }) {
  const [directory, setDirectory] = useState('D:\\My_project\\裁判员数据库\\比赛资料库\\data')
  const [preview, setPreview] = useState<{ path: string; summary: Record<string, unknown> }>()
  const [result, setResult] = useState<Record<string, unknown>>()
  const [confirm, setConfirm] = useState(false)
  const action = useAction()
  const canImport = preview && preview.path === directory.trim()
  return <section className="panel"><h2>旧比赛资料库导入</h2>
    <form className="mt-4" onSubmit={event => {
      event.preventDefault()
      const path = directory.trim()
      setPreview(undefined)
      setResult(undefined)
      void action.run(async () => setPreview({ path, summary: await api.legacyImport(path, true) }))
    }}>
      <label>旧资料库 data 目录<input required disabled={action.busy} value={directory} onChange={event => {
        setDirectory(event.target.value)
        setPreview(undefined)
        setResult(undefined)
      }} /></label>
      <div className="flex flex-wrap gap-2"><button disabled={!directory.trim() || action.busy}>预演检查（dry-run）</button>
        <button type="button" disabled={!canImport || action.busy} onClick={() => { action.clearError(); setConfirm(true) }}>正式导入</button></div>
    </form>
    {!confirm && <Alert message={action.error} />}
    {preview && <LegacySummary heading="待迁预览" summary={preview.summary} />}
    {result && <LegacySummary heading="导入结果" summary={result} />}
    {confirm && canImport && <Modal title="确认正式导入" busy={action.busy} onClose={() => setConfirm(false)} actions={<>
      <button data-autofocus disabled={action.busy} onClick={() => setConfirm(false)}>取消</button>
      <button className="primary" disabled={action.busy} onClick={() => void action.run(async () => {
        const imported = await api.legacyImport(preview.path, false)
        setResult(imported)
        setPreview(undefined)
        setConfirm(false)
        onImport()
      })}>确认导入</button></>}>
      <p className="break-all">从 {preview.path} 迁入当前资料库。</p><Alert message={action.error} />
    </Modal>}
  </section>
}

function LegacySummary({ heading, summary }: { heading: string; summary: Record<string, unknown> }) {
  return <div className="notice" role="status"><strong>{heading}</strong>
    <dl>{Object.entries(summary).map(([key, value]) => <div className="mt-1" key={key}>
      <dt>{legacyLabels[key] ?? key}</dt><dd>{Array.isArray(value) ? `${value.length} 条` : typeof value === 'boolean' ? value ? '是' : '否' : typeof value === 'object' && value !== null ? <pre className="result">{JSON.stringify(value, null, 2)}</pre> : String(value ?? '—')}</dd>
    </div>)}</dl>
    {Object.values(summary).some(Array.isArray) && <details className="mt-2"><summary>查看预览清单</summary><pre className="result">{JSON.stringify(summary, null, 2)}</pre></details>}
  </div>
}
