import { useState } from 'react'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import type { Referee } from '../types/api'
import { Alert, ConfirmDialog, Empty, Loading, Modal, PageHeading, useAction, useResource } from '../components/ui'

export default function RefereesPage() {
  const [q, setQ] = useState(''), [editing, setEditing] = useState<Referee | 'new'>(), [deleting, setDeleting] = useState<Referee>()
  const resource = useResource(() => api.referees(q), [q]), action = useAction()
  return <><PageHeading eyebrow="OFFICIALS" title="裁判员管理" description="维护裁判档案与执裁关联，复盘责任清晰可查。" actions={<button className="primary" onClick={() => setEditing('new')}><Plus size={18} />新增裁判员</button>} />
    <div className="filter-bar"><label className="search-field"><input aria-label="搜索裁判员" placeholder="输入裁判员姓名…" value={q} onChange={e => setQ(e.target.value)} /></label></div>
    <Alert message={resource.error} retry={resource.reload} /><Alert message={action.error} />
    {resource.loading ? <Loading /> : resource.data?.items.length ? <div className="referee-grid">{resource.data.items.map(ref => <article className="panel referee-card" key={ref.id}><span className="avatar">{ref.name.slice(-2)}</span><div><h2>{ref.name}</h2><p className="muted">{ref.level || '等级未填写'} · 执裁 {ref.match_count} 场</p><p>{ref.notes || '暂无备注'}</p><Link className="mt-2 inline-block text-sm" to={`/stats?${new URLSearchParams({ referee_id: ref.id })}`}>查看统计</Link></div><div className="flex gap-2"><button className="icon-button" aria-label={`编辑 ${ref.name}`} onClick={() => setEditing(ref)}><Pencil size={16} /></button><button className="icon-button" aria-label={`删除 ${ref.name}`} onClick={() => setDeleting(ref)}><Trash2 size={16} /></button></div></article>)}</div> : !resource.error && <Empty>暂无裁判员</Empty>}
    {editing && <RefereeForm referee={editing === 'new' ? undefined : editing} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); resource.reload() }} />}
    {deleting && <ConfirmDialog title="删除裁判员" description={`确认删除 ${deleting.name}？已关联比赛的裁判员无法删除。`} busy={action.busy} error={action.error} onCancel={() => setDeleting(undefined)} onConfirm={() => void action.run(async () => { await api.deleteReferee(deleting.id); setDeleting(undefined); resource.reload() })} />}
  </>
}
function RefereeForm({ referee, onClose, onSaved }: { referee?: Referee; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ name: referee?.name ?? '', level: referee?.level ?? '', notes: referee?.notes ?? '' }), action = useAction()
  return <Modal title={referee ? '编辑裁判员' : '新增裁判员'} busy={action.busy} onClose={onClose} actions={<><button data-autofocus disabled={action.busy} onClick={onClose}>取消</button><button type="submit" form="referee-form" className="primary" disabled={action.busy}>保存裁判员</button></>}><form id="referee-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { if (referee) await api.updateReferee(referee.id, form); else await api.createReferee(form); onSaved() }) }}>
    {(['name', 'level', 'notes'] as const).map((key, index) => <label key={key}>{['姓名', '等级', '备注'][index]}<input required={key === 'name'} value={form[key]} onChange={e => setForm({ ...form, [key]: e.target.value })} /></label>)}<Alert message={action.error} /></form></Modal>
}
