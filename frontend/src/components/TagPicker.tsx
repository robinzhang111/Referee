import { useState } from 'react'
import { api } from '../api'
import type { TagGroup } from '../types/api'
import { Alert, useAction } from './ui'

export default function TagPicker({ groups, value, onChange, onCreated }: { groups: TagGroup[]; value: string[]; onChange: (ids: string[]) => void; onCreated: () => void }) {
  const [name, setName] = useState(''), action = useAction()
  return <div className="tag-picker">{groups.map(group => <fieldset key={group.group_name}><legend>{group.group_name}<span className="muted"> / {group.tags.length}</span></legend>
    <div className="tag-grid">{group.tags.map(tag => <button type="button" key={tag.id} aria-pressed={value.includes(tag.id)} className={`tag ${value.includes(tag.id) ? 'selected' : ''}`} onClick={() => onChange(value.includes(tag.id) ? value.filter(id => id !== tag.id) : [...value, tag.id])}>{tag.name}</button>)}</div>
  </fieldset>)}<div className="custom-tag"><input aria-label="自定义标签名称" value={name} onChange={e => setName(e.target.value)} placeholder="添加自定义标签" maxLength={80} /><button type="button" disabled={!name.trim() || action.busy} onClick={() => void action.run(async () => { const tag = await api.createTag(name.trim()); onChange([...value, tag.id]); setName(''); onCreated() })}>添加标签</button></div><Alert message={action.error} /></div>
}
