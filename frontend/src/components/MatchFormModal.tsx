import { useState } from 'react'
import { api } from '../api'
import type { MatchInput, MatchSummary, OfficialRole } from '../types/api'
import { Alert, Modal, useAction, useResource } from './ui'

const emptyMatch: MatchInput = { match_format: '5v5', match_date: new Date().toLocaleDateString('en-CA'), match_time: '', event_name: '', group_name: '', game_number: '', home_team: '', away_team: '', score: '', winner: '', foul_counts: '', tdu_notes: '', special_incidents: '', notes: '', officials: {} }
export default function MatchFormModal({ match, onClose, onSaved }: { match?: MatchSummary; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<MatchInput>(() => match ? {
    match_format: match.match_format, match_date: match.match_date, match_time: match.match_time, event_name: match.event_name,
    group_name: match.group_name, game_number: match.game_number, home_team: match.home_team, away_team: match.away_team,
    score: match.score, winner: match.winner, foul_counts: match.foul_counts, tdu_notes: match.tdu_notes,
    special_incidents: match.special_incidents, notes: match.notes,
    officials: Object.fromEntries(Object.entries(match.officials).map(([role, ref]) => [role, ref?.name ?? ''])),
  } : { ...emptyMatch, officials: {} })
  const action = useAction(), refs = useResource(api.referees)
  function field<K extends keyof MatchInput>(key: K, value: MatchInput[K]) { setForm(current => ({ ...current, [key]: value })) }
  const fields = [['match_date', '比赛日期', 'date', true], ['match_time', '开赛时间', 'time', false], ['event_name', '赛事名称', 'text', true], ['group_name', '组别', 'text', false], ['game_number', '场次编号', 'text', false], ['home_team', '主队', 'text', true], ['away_team', '客队', 'text', true], ['score', '比分', 'text', false], ['winner', '胜方', 'text', false], ['foul_counts', '犯规次数', 'text', false]] as const
  return <Modal title={match ? '编辑比赛档案' : '新建比赛档案'} busy={action.busy} onClose={onClose} actions={<><button data-autofocus disabled={action.busy} onClick={onClose}>取消</button><button form="match-form" type="submit" className="primary" disabled={action.busy}>{action.busy ? '保存中…' : '保存比赛'}</button></>}>
    <form id="match-form" onSubmit={e => { e.preventDefault(); void action.run(async () => {
      const { officials, ...values } = form
      const payload = { ...values, officials: Object.fromEntries(Object.entries(officials).filter(([role, name]) => name?.trim() && (form.match_format === '5v5' || role !== 'U2'))) }
      if (match) await api.updateMatch(match.id, payload); else await api.createMatch(payload)
      onSaved()
    }) }}>
      <label>赛制<select value={form.match_format} onChange={e => setForm(current => ({ ...current, match_format: e.target.value as MatchInput['match_format'], officials: e.target.value === '3v3' ? { CC: current.officials.CC, U1: current.officials.U1 } : current.officials }))}><option value="5v5">5v5 · 五人制</option><option value="3v3">3v3 · 三人制</option></select></label>
      <div className="form-grid">{fields.map(([key, label, type, required]) => <label key={key}>{label}{required && ' *'}<input type={type} required={required} value={form[key]} onChange={e => field(key, e.target.value)} /></label>)}</div>
      <h3>执裁组</h3><datalist id="referee-names">{refs.data?.items.map(ref => <option key={ref.id} value={ref.name} />)}</datalist>
      <div className="form-grid">{(['CC', 'U1', ...(form.match_format === '5v5' ? ['U2'] : [])] as OfficialRole[]).map(role => <label key={role}>{role} 裁判<input list="referee-names" value={form.officials[role] ?? ''} onChange={e => field('officials', { ...form.officials, [role]: e.target.value })} /></label>)}</div>
      {(['tdu_notes', 'special_incidents', 'notes'] as const).map((key, index) => <label key={key}>{['T / D / U 记录', '特殊情况', '比赛备注'][index]}<textarea rows={2} value={form[key]} onChange={e => field(key, e.target.value)} /></label>)}
      <Alert message={action.error} />
    </form>
  </Modal>
}
