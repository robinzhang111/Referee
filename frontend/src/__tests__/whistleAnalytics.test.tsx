import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { api, setMockMode } from '../api'
import { resetMockData } from '../api/mockData'

beforeEach(() => {
  resetMockData()
  setMockMode(true)
})

const renderApp = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

it('工作台支持一键标节次（防误触跳转/重设）、波形分节线、快捷键 N 不打断播放补备注与按节筛选候选', async () => {
  const user = userEvent.setup()
  renderApp('/workbench?match_id=match-1&media_id=media-1')

  const toolbar = await screen.findByLabelText('节次分界与漏哨快捷工具')
  // 波形时间轴已有 Q1 / Q2 分节线
  expect(screen.getByRole('button', { name: '波形分节 Q1' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '波形分节 Q2' })).toBeInTheDocument()

  // 未标记的 Q3 点击即标记；已标记的 Q2 点击跳转，点重设按钮才更新
  await user.click(within(toolbar).getByRole('button', { name: 'Q3' }))
  expect(await screen.findByText(/已标记 Q3 开始于/)).toBeInTheDocument()
  await user.click(within(toolbar).getByRole('button', { name: '更新 Q2 为当前时间' }))
  expect(await screen.findByText(/已标记 Q2 开始于/)).toBeInTheDocument()

  // 切换到哨声候选后再按 N：不强切 Tab，弹出轻量漏哨快捷备注条，回车保存备注
  await user.click(screen.getByRole('tab', { name: /哨声候选/ }))
  fireEvent.keyDown(window, { key: 'n' })
  expect(await screen.findByText(/已标记漏哨（漏哨.*播放不中断/)).toBeInTheDocument()
  expect(screen.getByRole('tab', { name: /哨声候选/ })).toHaveAttribute('aria-selected', 'true')
  const quickNoteInput = screen.getByPlaceholderText(/补填一句话原因/)
  await user.type(quickNoteInput, '漏吹打手犯规{enter}')
  expect(await screen.findByText(/已为「漏哨.*」保存漏哨备注：漏吹打手犯规/)).toBeInTheDocument()

  // 候选项展示短/长/双哨徽章、按节次筛选并支持人工修正
  const candidatesPanel = screen.getByRole('tabpanel', { name: '哨声候选' })
  expect(within(candidatesPanel).getAllByText('短哨').length).toBeGreaterThan(0)
  expect(within(candidatesPanel).getAllByText('长哨').length).toBeGreaterThan(0)
  expect(within(candidatesPanel).getAllByText('双哨').length).toBeGreaterThan(0)
  const periodGroup = within(candidatesPanel).getByRole('group', { name: '按节次筛选候选' })
  await user.click(within(periodGroup).getByRole('button', { name: /Q2/ }))
  expect(within(periodGroup).getByRole('button', { name: /Q2/ })).toHaveClass('active')
  await user.click(within(periodGroup).getByRole('button', { name: /全部节次/ }))

  // 选中第一条候选并修正哨音类型为双哨
  await user.click(within(candidatesPanel).getByRole('button', { name: /00:24\.0/ }))
  const typeSelect = await screen.findByLabelText('修正哨音类型')
  await user.selectOptions(typeSelect, 'double')
  expect(await screen.findByText('已修正哨音类型为「双哨」。')).toBeInTheDocument()
})

it('比赛详情页展示本场鸣哨与执裁数据看板并支持点击节次与哨音类型下钻筛选片段', async () => {
  const user = userEvent.setup()
  await api.createNoCall('media-1', { time_sec: 105.2 })
  renderApp('/matches/match-1')

  const card = await screen.findByLabelText('本场鸣哨与执裁数据')
  expect(within(card).getByText('分节鸣哨柱状图（Q1–Q4 / OT）')).toBeInTheDocument()
  expect(within(card).getByLabelText('Q1 共 2 声哨')).toBeInTheDocument()
  expect(within(card).getByLabelText('Q2 共 3 声哨')).toBeInTheDocument()
  expect(within(card).getByText('漏哨 01:45')).toBeInTheDocument()

  // 点击看板「漏哨」筛选下方片段
  const typeFilterGroup = within(card).getByRole('group', { name: '按哨音类型筛选本场片段' })
  await user.click(within(typeFilterGroup).getByRole('button', { name: '漏哨' }))
  expect(await screen.findByText('哨音：漏哨')).toBeInTheDocument()
  await waitFor(() => {
    expect(screen.getByText('1 / 3')).toBeInTheDocument()
  })
  // 点击清除筛选恢复全部
  await user.click(screen.getByRole('button', { name: '清除筛选' }))
  await waitFor(() => {
    expect(screen.queryByText('哨音：漏哨')).not.toBeInTheDocument()
  })
})

it('复盘库支持漏哨快捷筛选芯片并在真实模式使用冻结契约端点', async () => {
  const user = userEvent.setup()
  await api.createNoCall('media-1', { time_sec: 45 })
  const { unmount } = renderApp('/reviews')

  const chipGroup = await screen.findByRole('group', { name: '快捷筛选' })
  const noCallChip = within(chipGroup).getByRole('button', { name: /漏哨/ })
  expect(noCallChip).toHaveTextContent('1')
  await user.click(noCallChip)
  await waitFor(() => {
    expect(screen.getAllByRole('button', { name: /播放复盘/ })).toHaveLength(1)
  })
  expect(screen.getByRole('button', { name: '播放复盘 漏哨 00:45' })).toBeInTheDocument()

  unmount()
  setMockMode(false)
  const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json({}))
  await api.matchWhistleAnalytics('match-1')
  await api.createNoCall('media-1', { time_sec: 30, pre_roll_sec: 10, post_roll_sec: 4 })
  await api.search({ whistle_type: 'no_call' })
  expect(fetchSpy.mock.calls.map(([path]) => path)).toEqual([
    '/api/matches/match-1/whistle-analytics',
    '/api/media/media-1/no-call',
    '/api/search/clips?whistle_type=no_call',
  ])
  fetchSpy.mockRestore()
})
