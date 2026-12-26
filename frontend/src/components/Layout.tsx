import { useEffect, useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
  Activity, Archive, Bot, ChartNoAxesColumn, Clapperboard, DatabaseBackup,
  LibraryBig, Moon, PanelLeftClose, PanelLeftOpen, Settings, ShieldCheck, Sun, Users,
} from 'lucide-react'
import { api, useMockMode } from '../api'
import { Alert, Modal, useAction, useResource } from './ui'

const THEME_KEY = 'referee_review_theme'
const SIDEBAR_KEY = 'referee_review_sidebar_collapsed'
type ThemeMode = 'dark' | 'light'

function readInitialTheme(): ThemeMode {
  try { return window.localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark' } catch { return 'dark' }
}
function readInitialCollapsed(): boolean {
  try { return window.localStorage.getItem(SIDEBAR_KEY) === '1' } catch { return false }
}

const WORKSPACE_LINKS = [
  ['/matches', '比赛档案', Archive],
  ['/workbench', '截片工作台', Clapperboard],
  ['/reviews', '跨场复盘库', LibraryBig],
] as const

const ADMIN_LINKS = [
  ['/referees', '裁判员管理', Users],
  ['/stats', '统计看板', ChartNoAxesColumn],
  ['/agent-eval', 'Agent 评测台', Bot],
  ['/maintenance', '系统维护', Settings],
] as const

export default function Layout({ children }: { children: ReactNode }) {
  const location = useLocation()
  const mock = useMockMode(), health = useResource(api.health, [mock])
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme)
  const [collapsed, setCollapsed] = useState<boolean>(readInitialCollapsed)
  const [backupOpen, setBackupOpen] = useState(false), [target, setTarget] = useState(''), [result, setResult] = useState('')
  const action = useAction()

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try { window.localStorage.setItem(THEME_KEY, theme) } catch { /* ignore */ }
  }, [theme])

  function toggleSidebar() {
    setCollapsed(prev => {
      const next = !prev
      try { window.localStorage.setItem(SIDEBAR_KEY, next ? '1' : '0') } catch { /* ignore */ }
      return next
    })
  }

  const nextTheme: ThemeMode = theme === 'dark' ? 'light' : 'dark'
  return <div className="app-shell">
    <aside className={`app-sidebar ${collapsed ? 'collapsed' : ''}`}>
      <div className="sidebar-brand">
        <NavLink to="/matches" className="brand" title="临场 · 裁判复盘工作台">
          <span className="brand-mark"><ShieldCheck size={21} /></span>
          {!collapsed && <span className="brand-text">临场<span className="brand-sub">REFEREE STUDIO / V2</span></span>}
        </NavLink>
      </div>
      <nav aria-label="主导航" className="sidebar-nav">
        <div className="nav-group">
          {!collapsed && <span className="nav-group-title">核心工作区</span>}
          {WORKSPACE_LINKS.map(([to, label, Icon]) => (
            <NavLink key={to} to={to} title={label}>
              <Icon size={17} />
              <span className="nav-label">{label}</span>
            </NavLink>
          ))}
        </div>
        <div className="nav-group">
          {!collapsed && <span className="nav-group-title">档案与管理</span>}
          {ADMIN_LINKS.map(([to, label, Icon]) => (
            <NavLink key={to} to={to} title={label}>
              <Icon size={17} />
              <span className="nav-label">{label}</span>
            </NavLink>
          ))}
        </div>
      </nav>
    </aside>

    <div className="app-main-wrap">
      <header className="app-topbar">
        <div className="app-topbar-left">
          <button
            type="button"
            className="sidebar-toggle"
            aria-expanded={!collapsed}
            aria-label={collapsed ? '展开左侧导航' : '收起左侧导航'}
            title={collapsed ? '展开左侧导航' : '收起左侧导航'}
            onClick={toggleSidebar}
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            <span>{collapsed ? '展开导航' : '收起导航'}</span>
          </button>
          <span className="nav-note">每一次判罚，都值得回看。</span>
        </div>
        <div className="header-actions">
          <span className={`system-status ${health.data?.db_ready ? 'online' : ''}`}>
            <Activity size={14} />{health.loading ? '连接中' : health.data?.db_ready ? '系统就绪' : '服务未连接'}
          </span>
          <button
            type="button"
            className="theme-toggle"
            aria-label={theme === 'dark' ? '切换浅色模式' : '切换深色模式'}
            title={theme === 'dark' ? '切换浅色模式' : '切换深色模式'}
            onClick={() => setTheme(nextTheme)}
          >
            {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            <span>{theme === 'dark' ? '浅色' : '深色'}</span>
          </button>
          <button className="backup-button" onClick={() => { setBackupOpen(true); setResult(''); action.clearError() }}>
            <DatabaseBackup size={15} /><span>数据备份</span>
          </button>
        </div>
      </header>
      {mock && <div className="mode-banner">模拟联调环境 · 合成视频 / 模拟波形 / 内存数据，刷新后重置</div>}
      <main key={String(mock)} className="main-content">
        <div key={location.pathname} className="route-stage">{children}</div>
      </main>
      <footer>临场 · 裁判复盘工作台 <span>V2 Studio / AI 优先截片 · 定格标注 · 离线简报</span></footer>
    </div>

    {backupOpen && <Modal title="数据库备份" busy={action.busy} onClose={() => setBackupOpen(false)} actions={<button form="backup-form" type="submit" className="primary" disabled={action.busy || mock}>创建备份</button>}>
      <p className="muted">填写后端服务器上的备份目录。备份结果含数据库完整性与校验信息。</p>
      {mock && <p className="notice">Mock 模式不生成数据库备份，请切换真实 API。</p>}
      <form id="backup-form" onSubmit={e => { e.preventDefault(); void action.run(async () => { const value = await api.backup(target); setResult(`${value.backup_db_path}\n完整性：${value.integrity} / 外键：${value.foreign_keys}\nSHA-256：${value.sha256}`) }) }}><label>目标目录<input required value={target} onChange={e => setTarget(e.target.value)} placeholder="D:/backups/20261201" /></label></form>
      <Alert message={action.error} />{result && <pre className="result" role="status">{result}</pre>}
    </Modal>}
  </div>
}
