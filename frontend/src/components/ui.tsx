import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertCircle, Check, Copy, LoaderCircle, X } from 'lucide-react'
import { sourceLabels, type StartSource } from '../types/api'

export function errorText(error: unknown) { return error instanceof Error ? error.message : String(error) }
export function timeLabel(seconds: number) {
  const value = Math.max(0, seconds || 0)
  return `${Math.floor(value / 60).toString().padStart(2, '0')}:${(value % 60).toFixed(1).padStart(4, '0')}`
}
export function useResource<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T>(), [error, setError] = useState(''), [loading, setLoading] = useState(true), [version, setVersion] = useState(0)
  useEffect(() => {
    let active = true; setLoading(true); setError('')
    loader().then(value => { if (active) setData(value) }).catch(error => { if (active) setError(errorText(error)) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [...deps, version])
  return { data, error, loading, reload: () => setVersion(v => v + 1) }
}
export function useAction() {
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError('')
    try { await action(); return true } catch (error) { setError(errorText(error)); return false } finally { setBusy(false) }
  }
  return { busy, error, run, clearError: () => setError('') }
}
export function Alert({ message, retry }: { message?: string; retry?: () => void }) {
  return message ? <div className="alert" role="alert"><AlertCircle size={18} /><span>{message}</span>{retry && <button onClick={retry}>重试</button>}</div> : null
}
export function Loading() { return <div className="empty" role="status"><LoaderCircle className="spin" size={22} />正在加载…</div> }
export function Empty({ children }: { children: ReactNode }) { return <div className="empty">{children}</div> }
export function SourceBadge({ source }: { source: StartSource }) { return <span className={`badge source-${source}`}>{sourceLabels[source]}</span> }
export function PageHeading({ eyebrow, title, description, actions }: { eyebrow: string; title: string; description: string; actions?: ReactNode }) {
  return <div className="page-heading"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="muted">{description}</p></div><div className="flex flex-wrap gap-2">{actions}</div></div>
}
export function Modal({ title, children, onClose, actions, drawer = false, busy = false }: { title: string; children: ReactNode; onClose: () => void; actions?: ReactNode; drawer?: boolean; busy?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-label={title} className={drawer ? 'modal drawer' : 'modal'} onCancel={e => { e.preventDefault(); if (!busy) onClose() }}>
    <div className="modal-header"><h2>{title}</h2><div className="flex items-center gap-2">{actions}<button className="icon-button" disabled={busy} onClick={onClose} aria-label="关闭弹窗"><X size={20} /></button></div></div>
    <div className="modal-body">{children}</div>
  </dialog>
}
export function ConfirmDialog({ title, description, busy, error, onCancel, onConfirm }: { title: string; description: string; busy?: boolean; error?: string; onCancel: () => void; onConfirm: () => void }) {
  return <Modal title={title} busy={busy} onClose={onCancel} actions={<><button data-autofocus disabled={busy} onClick={onCancel}>取消</button><button className="danger" disabled={busy} onClick={onConfirm}>{busy ? '处理中…' : '确认删除'}</button></>}><p>{description}</p><Alert message={error} /></Modal>
}
export function CopyPathButton({ value, label = '复制路径' }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }
  return <button type="button" className="icon-button" aria-label={label} title={copied ? '已复制' : label} onClick={() => void copy()}>
    {copied ? <Check size={14} /> : <Copy size={14} />}
  </button>
}
