import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { api, setMockMode } from '../api'
import { resetMockData } from '../api/mockData'

beforeEach(() => { resetMockData(); setMockMode(true) })

const renderApp = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

it('从顶栏进入看板，展示概览和 SVG 趋势，赛制筛选同步更新', async () => {
  const user = userEvent.setup()
  renderApp('/matches')
  await user.click(screen.getByRole('link', { name: '统计看板' }))
  expect(await screen.findByText('4 / 6 个片段已复盘')).toBeInTheDocument()
  expect(screen.getByRole('progressbar', { name: '复盘完成率' })).toHaveValue(0.6667)
  expect(screen.getByRole('img', { name: '2026-11，3 场比赛，6 个片段' })).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('赛制'), '3v3')
  expect(await screen.findByText('5v5 0 场 · 3v3 1 场')).toBeInTheDocument()
  expect(screen.getByRole('img', { name: '2026-11，1 场比赛，2 个片段' })).toBeInTheDocument()
})

it('从裁判档案进入个人看板，切换裁判并打开近期比赛', async () => {
  const user = userEvent.setup()
  renderApp('/referees')
  const card = (await screen.findByRole('heading', { name: '张明' })).closest('article')!
  await user.click(within(card).getByRole('link', { name: '查看统计' }))
  expect(await screen.findByRole('heading', { name: '张明' })).toBeInTheDocument()
  expect(screen.getByLabelText('统计视角')).toHaveValue('ref-1')
  expect(screen.getByRole('heading', { name: '执裁岗位' })).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('统计视角'), 'ref-3')
  expect(await screen.findByRole('heading', { name: '王启' })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: '张明' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: '青松队 vs 飞扬队' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: '海川队 vs 北辰队' }))
  expect(await screen.findByRole('heading', { name: /海川队.*北辰队/ })).toBeInTheDocument()
})

it('点击高频标签后实际筛选复盘片段，移除预设后恢复全部', async () => {
  const user = userEvent.setup()
  renderApp('/stats')
  const tag = await screen.findByRole('link', { name: /拉人.*犯规/ })
  expect(tag).toHaveAttribute('href', '/reviews?tag_id=tag-0-1')
  await user.click(tag)
  expect(await screen.findByRole('heading', { name: '跨场复盘库' })).toBeInTheDocument()
  expect(await screen.findByText('预设标签：拉人')).toBeInTheDocument()
  expect(await screen.findAllByRole('button', { name: '播放复盘 Q1 拉人判罚' })).toHaveLength(3)
  expect(screen.queryByRole('button', { name: '播放复盘 Q1 带球走判罚' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: '移除预设标签' }))
  await waitFor(() => expect(screen.getAllByRole('button', { name: /播放复盘/ })).toHaveLength(6))
})

it('Mock 根据当前复盘与多标签实时聚合，并在真实模式使用约定端点', async () => {
  const review = await api.review('clip-0-0')
  await api.saveReview(review.clip_id, {
    review_status: review.review_status, call_result: 'incorrect', whistle_referee_id: review.whistle_referee_id,
    summary: review.summary, notes: review.notes, tag_ids: ['tag-0-1', 'tag-1-1'],
  })
  const overview = await api.statsOverview()
  expect(overview.clip_count).toBe(6)
  expect(overview.call_result_breakdown).toEqual({ correct: 3, missed: 0, incorrect: 1, discuss: 1, unset: 1 })
  expect(overview.top_tags.map(tag => [tag.tag_id, tag.count])).toEqual([['tag-1-1', 4], ['tag-0-1', 3]])
  expect((await api.refereeStats('ref-1')).call_result_breakdown.incorrect).toBe(1)
  await expect(api.refereeStats('missing')).rejects.toMatchObject({ status: 404 })

  setMockMode(false)
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json({}))
  await api.statsOverview({ date_from: '2026-11-01', match_format: '3v3' })
  await api.refereeStats('ref-1', { date_to: '2026-11-30' })
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    '/api/stats/overview?date_from=2026-11-01&match_format=3v3',
    '/api/stats/referees/ref-1?date_to=2026-11-30',
  ])
})
