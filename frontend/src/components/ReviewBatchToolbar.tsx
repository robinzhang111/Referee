import { useState } from 'react'
import { api } from '../api'
import { reviewLabels, type ReviewStatus, type TagGroup } from '../types/api'
import { Alert, ConfirmDialog, Modal, useAction } from './ui'

export default function ReviewBatchToolbar({ ids, groups, onDone, onClear }: {
  ids: string[]
  groups: TagGroup[]
  onDone: (message: string, deleted?: boolean) => void
  onClear: () => void
}) {
  const action = useAction()
  const [dialog, setDialog] = useState<'tags' | 'delete'>()
  const [tags, setTags] = useState<string[]>([])
  function update(status: ReviewStatus | null, add_tag_ids: string[] = []) {
    void action.run(async () => {
      const result = await api.batchReview({ clip_ids: ids, review_status: status, call_result: null, add_tag_ids, remove_tag_ids: [] })
      onDone(`已更新 ${result.updated_count} 条复盘`)
    })
  }
  return <aside className="review-batch-toolbar" aria-label="批量复盘操作">
    <strong>已选 {ids.length} 条</strong>
    {Object.entries(reviewLabels).map(([status, label]) => <button key={status} disabled={action.busy} onClick={() => update(status as ReviewStatus)}>标为{label}</button>)}
    <button disabled={action.busy || !groups.some(group => group.tags.length)} onClick={() => { setTags([]); action.clearError(); setDialog('tags') }}>批量加标签</button>
    <button className="danger" disabled={action.busy} onClick={() => { action.clearError(); setDialog('delete') }}>批量删除</button>
    <button disabled={action.busy} onClick={onClear}>取消全选</button>
    {!dialog && <Alert message={action.error} />}
    {dialog === 'tags' && <Modal title="批量追加标签" busy={action.busy} onClose={() => setDialog(undefined)}
      actions={<button className="primary" disabled={!tags.length || action.busy} onClick={() => update(null, tags)}>追加标签</button>}>
      {groups.map(group => <fieldset className="mb-4" key={group.group_name}><legend>{group.group_name}</legend>
        <div className="tag-grid">{group.tags.map(tag => <button key={tag.id} type="button" disabled={action.busy}
          className={`tag ${tags.includes(tag.id) ? 'selected' : ''}`} aria-pressed={tags.includes(tag.id)}
          onClick={() => setTags(current => current.includes(tag.id) ? current.filter(id => id !== tag.id) : [...current, tag.id])}>{tag.name}</button>)}</div>
      </fieldset>)}
      <Alert message={action.error} />
    </Modal>}
    {dialog === 'delete' && <ConfirmDialog title="批量删除片段" description={`将永久删除所选的 ${ids.length} 条片段及复盘记录。`}
      busy={action.busy} error={action.error} onCancel={() => setDialog(undefined)} onConfirm={() => void action.run(async () => {
        const result = await api.batchDeleteClips(ids)
        onDone(`已删除 ${result.deleted_count} 条，${result.missing_ids.length} 条已不存在`, true)
      })} />}
  </aside>
}
