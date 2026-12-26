import { useLayoutEffect } from 'react'
import { Link, Navigate, Route, Routes, useSearchParams } from 'react-router-dom'
import { api, setReviewTagFromRoute } from './api'
import Layout from './components/Layout'
import { useResource } from './components/ui'
import MatchesPage from './pages/MatchesPage'
import MatchDetailPage from './pages/MatchDetailPage'
import WorkbenchPage from './pages/WorkbenchPage'
import ReviewLibraryPage from './pages/ReviewLibraryPage'
import RefereesPage from './pages/RefereesPage'
import MaintenancePage from './pages/MaintenancePage'
import StatsPage from './pages/StatsPage'
import AgentEvalPage from './pages/AgentEvalPage'

function TaggedReviewLibrary({ tagId }: { tagId: string }) {
  const catalog = useResource(() => api.tags())
  const tag = catalog.data?.groups.flatMap(group => group.tags).find(item => item.id === tagId)
  useLayoutEffect(() => {
    setReviewTagFromRoute(tagId)
    return () => setReviewTagFromRoute()
  }, [tagId])
  return <>
    <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
      <span className="badge">预设标签：{tag?.name ?? (catalog.loading ? '加载中' : '所选标签')}</span>
      <Link to="/reviews">移除预设标签</Link>
    </div>
    <ReviewLibraryPage />
  </>
}

function ReviewLibraryRoute() {
  const [params] = useSearchParams()
  const tagId = params.get('tag_id')
  return tagId ? <TaggedReviewLibrary key={tagId} tagId={tagId} /> : <ReviewLibraryPage />
}

export default function App() {
  return <Layout><Routes><Route path="/" element={<Navigate to="/matches" replace />} /><Route path="/matches" element={<MatchesPage />} /><Route path="/matches/:matchId" element={<MatchDetailPage />} /><Route path="/workbench" element={<WorkbenchPage />} /><Route path="/reviews" element={<ReviewLibraryRoute />} /><Route path="/referees" element={<RefereesPage />} /><Route path="/stats" element={<StatsPage />} /><Route path="/agent-eval" element={<AgentEvalPage />} /><Route path="/maintenance" element={<MaintenancePage />} /><Route path="*" element={<div className="empty">页面不存在，请通过顶部导航继续。</div>} /></Routes></Layout>
}
