import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import * as apiModule from '../api'
import { resetMockData } from '../api/mockData'
import MatchDetailPage from '../pages/MatchDetailPage'
import WorkbenchPage from '../pages/WorkbenchPage'

beforeEach(() => { resetMockData(); apiModule.setMockMode(true) })
afterEach(() => { vi.restoreAllMocks(); resetMockData() })

it('uploads on demand by default and supports opting into both flags, shows SSE progress and reloads ready clips', async () => {
  const media = (await apiModule.api.media('match-1')).items[0]
  const upload = vi.spyOn(apiModule, 'uploadMedia').mockImplementation(async (_match, _file, _kind, _progress, options) => {
    if (!options?.auto_process) return { duplicate: false, media }
    const run = await apiModule.api.startRun(media.id, {
      run_type: 'full', whistle_detector: 'auto', possession_detector: 'auto', auto_clip: options.auto_clip,
      params: { pre_roll_sec: 12, post_roll_sec: 3 },
    })
    return { duplicate: false, media, auto_run_id: run.id }
  })
  const { container } = render(<MemoryRouter initialEntries={['/matches/match-1']}>
    <Routes><Route path="/matches/:matchId" element={<MatchDetailPage />} /></Routes>
  </MemoryRouter>)
  const toggle = await screen.findByRole('checkbox', { name: '上传后自动扫描整场并截片' })
  expect(toggle).not.toBeChecked()
  await screen.findByText(/baseline_narrowband \+ video_motion_start/)
  const input = container.querySelector('input[accept="video/*,audio/*"]')!
  fireEvent.change(input, { target: { files: [new File(['video'], 'court.mp4', { type: 'video/mp4' })] } })
  expect(upload.mock.calls[0][4]).toEqual({ auto_process: false, auto_clip: false })
  await screen.findByRole('link', { name: /定向找片 · 主机位/ })
  fireEvent.click(toggle)
  fireEvent.change(input, { target: { files: [new File(['other'], 'other.mp4', { type: 'video/mp4' })] } })
  const card = await screen.findByRole('status', { name: /自动处理 主机位/ })
  expect(within(card).getByRole('progressbar')).toBeInTheDocument()
  await within(card).findByText(/自动截片 · 80%/, {}, { timeout: 2500 })
  await within(card).findByText(/自动处理完成 · 100% · 已生成 5 个片段/, {}, { timeout: 2500 })
  await screen.findByText('自动复盘 5')
  expect(within(card).getByRole('link', { name: '去时间轴微调' })).toHaveAttribute('href', '/workbench?match_id=match-1&media_id=media-1')
  expect(upload.mock.calls[1][4]).toEqual({ auto_process: true, auto_clip: true })
})

it('shows the selected whistle evidence and hides it for events without a timeline', async () => {
  render(<MemoryRouter initialEntries={['/workbench?match_id=match-1&media_id=media-1']}><WorkbenchPage /></MemoryRouter>)
  await userEvent.click(await screen.findByRole('tab', { name: /哨声候选/ }))
  expect(screen.queryByRole('region', { name: '回合控球证据' })).not.toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: '选择哨声 00:24.0' }))
  const evidence = screen.getByRole('region', { name: '回合控球证据' })
  expect(within(evidence).getByRole('img', { name: /A 队控球/ })).toBeInTheDocument()
  expect(within(evidence).getByRole('img', { name: /争抢/ })).toBeInTheDocument()
  expect(within(evidence).getByText(/进攻方：A 队 · 边界依据：模拟同队控球/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '选择哨声 00:58.0' }))
  expect(screen.queryByRole('region', { name: '回合控球证据' })).not.toBeInTheDocument()
})

it('saves workbench defaults and starts an auto-clip run through the form', async () => {
  render(<MemoryRouter initialEntries={['/workbench?match_id=match-1&media_id=media-1']}><WorkbenchPage /></MemoryRouter>)
  await userEvent.click(await screen.findByRole('button', { name: '高级设置' }))
  const save = await screen.findByRole('button', { name: '设为默认配置' })
  await waitFor(() => expect(save).toBeEnabled())
  const start = apiModule.api.startRun
  const submit = vi.spyOn(apiModule.api, 'startRun').mockImplementation(start)
  const input = screen.getByLabelText('前滚（秒）')
  await userEvent.clear(input)
  await userEvent.type(input, '8.5')
  expect(input).toHaveValue(8.5)
  await userEvent.click(save)
  await screen.findByText('已保存默认流水线配置。')
  expect((await apiModule.api.pipelineDefaults()).pre_roll_sec).toBe(8.5)
  fireEvent.click(screen.getByRole('button', { name: '分析并自动截片' }))
  expect(submit).toHaveBeenCalledWith('media-1', expect.objectContaining({ auto_clip: true, params: { pre_roll_sec: 8.5, post_roll_sec: 8 } }))
  await screen.findByText(/模拟检测完成 · 100% · 5 个事件 · 已生成 5 个片段/, {}, { timeout: 2500 })
})
