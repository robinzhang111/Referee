import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import * as client from '../api'
import { resetMockData } from '../api/mockData'
import { parseMemoryPoints } from '../components/TargetedSearch'
import type { TargetedSearchOut } from '../types/api'
import MaintenancePage from '../pages/MaintenancePage'
import MatchDetailPage from '../pages/MatchDetailPage'
import WorkbenchPage from '../pages/WorkbenchPage'

beforeEach(() => { resetMockData(); client.setMockMode(true) })
afterEach(() => { vi.restoreAllMocks(); resetMockData() })

it('parses three time formats and reports invalid lines without silently dropping them', () => {
  expect(parseMemoryPoints('18:00 掩护犯规\n1:08:10 违体\n92.5', 90, 5000)).toEqual([
    { center_sec: 1080, radius_sec: 90, label: '掩护犯规' },
    { center_sec: 4090, radius_sec: 90, label: '违体' },
    { center_sec: 92.5, radius_sec: 90, label: '' },
  ])
  expect(() => parseMemoryPoints('18:00\n12:65', 90, 5000)).toThrow('第 2 行')
  expect(() => parseMemoryPoints('18:00', 90, 100)).toThrow('超出素材时长')
  expect(() => parseMemoryPoints('1\n'.repeat(21), 90, 100)).toThrow('1–20')
})

it('searches two windows, auditions at the whistle, and refines only the checked event with the video table zone', async () => {
  const user = userEvent.setup()
  const search = vi.spyOn(client.api, 'targetedWhistleSearch')
  const refine = vi.spyOn(client.api, 'refineBoundaries')
  const { container } = render(<MemoryRouter initialEntries={['/workbench?match_id=match-1&media_id=media-1']}><WorkbenchPage /></MemoryRouter>)
  await user.click(await screen.findByRole('button', { name: '按记忆时间找片' }))
  await screen.findByRole('heading', { name: '按记忆时间定向找片' })
  const video = container.querySelector('video')!
  Object.defineProperties(video, { videoWidth: { value: 960 }, videoHeight: { value: 540 }, duration: { value: 180 } })
  fireEvent.loadedMetadata(video)
  video.currentTime = 88.25
  await user.click(screen.getByRole('button', { name: '+ 将当前播放时间加入记忆点' }))
  expect(screen.getByLabelText('记忆时间与备注')).toHaveValue('88.25')
  fireEvent.change(screen.getByLabelText('记忆时间与备注'), { target: { value: '00:24 掩护犯规\n0:02:38 违体' } })
  await user.selectOptions(screen.getByLabelText('搜索半径'), '30')
  await user.click(screen.getByRole('button', { name: '秒级搜附近哨声' }))
  await screen.findByText(/定向搜索命中 2 声哨声/)
  expect(search).toHaveBeenCalledWith('media-1', { whistle_detector: 'auto', windows: [
    { center_sec: 24, radius_sec: 30, label: '掩护犯规' },
    { center_sec: 158, radius_sec: 30, label: '违体' },
  ] })
  expect(screen.getAllByRole('checkbox', { name: /勾选哨声/ })).toHaveLength(2)
  expect(screen.getByRole('option', { name: 'VLM 语义理解引擎' })).toBeDisabled()
  const first = screen.getByRole('checkbox', { name: '勾选哨声 00:24.0' })
  const candidate = first.closest('.candidate') as HTMLElement
  await user.click(within(candidate).getByRole('button', { name: /00:24.0/ }))
  expect(video.currentTime).toBe(24)
  await user.click(first)
  await user.click(screen.getByRole('button', { name: '标定记录台区域' }))
  const frame = screen.getByRole('region', { name: '记录台框选画面' })
  vi.spyOn(frame, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 400, height: 400 } as DOMRect)
  fireEvent.pointerDown(frame, { pointerId: 1, button: 0, clientX: 40, clientY: 200 })
  fireEvent.pointerUp(frame, { pointerId: 1, button: 0, clientX: 360, clientY: 290 })
  expect(screen.getByText('已框选记录台')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /对选中哨声跑 AI 双向定界并截片/ }))
  const result: TargetedSearchOut = await search.mock.results[0].value
  expect(refine).toHaveBeenCalledWith('media-1', {
    event_ids: [result.items[0].id], possession_detector: 'auto', reporting_end_detector: 'auto',
    use_vlm: false, table_zone: [0.1, 0.5, 0.9, 0.9], pre_roll_sec: 12, post_roll_sec: 8, auto_clip: true,
  })
  await screen.findByText(/模拟双向定界完成/)
  const detail = screen.getByLabelText('事件定界详情')
  await within(detail).findByText('起点 · AI 识别球权起点')
  expect(within(detail).getByText('终点 · AI 识别报告结束')).toBeInTheDocument()
  expect(within(detail).getByText(/裁判报号后离开所选记录台区域/)).toBeInTheDocument()
  expect(within(candidate).getByText(/球权转换后进攻方/)).toBeInTheDocument()
  const clips = await client.api.clips('match-1')
  expect(clips.items.filter(clip => result.items.some(event => event.id === clip.whistle_event_id)).map(clip => clip.whistle_event_id)).toEqual([result.items[0].id])
  expect((await client.api.events('media-1', { run_id: result.run.id })).items[1].end_source).toBe('fallback')
  await user.click(screen.getByRole('tab', { name: /已生成片段/ }))
  expect(await within(screen.getByRole('tabpanel', { name: '已生成片段' })).findByText('掩护犯规')).toBeInTheDocument()
})

it('archives a video by default, links to its workbench, and still allows whole-match processing', async () => {
  const media = (await client.api.media('match-1')).items[0]
  const upload = vi.spyOn(client, 'uploadMedia').mockResolvedValue({ duplicate: false, media })
  const { container } = render(<MemoryRouter initialEntries={['/matches/match-1']}><Routes>
    <Route path="/matches/:matchId" element={<MatchDetailPage />} />
  </Routes></MemoryRouter>)
  const toggle = await screen.findByRole('checkbox', { name: '上传后自动扫描整场并截片' })
  expect(toggle).not.toBeChecked()
  const input = container.querySelector('input[accept="video/*,audio/*"]')!
  fireEvent.change(input, { target: { files: [new File(['a'], 'a.mp4')] } })
  expect(await screen.findByRole('link', { name: /定向找片 · 主机位/ })).toHaveAttribute('href', '/workbench?match_id=match-1&media_id=media-1')
  expect(upload.mock.calls[0][4]).toEqual({ auto_process: false, auto_clip: false })
  await userEvent.click(toggle)
  fireEvent.change(input, { target: { files: [new File(['b'], 'b.mp4')] } })
  await waitFor(() => expect(upload.mock.calls[1][4]).toEqual({ auto_process: true, auto_clip: true }))
})

it('saves VLM endpoint and model, shows live readiness, and keeps API keys out of the form', async () => {
  const save = vi.spyOn(client.api, 'savePipelineDefaults')
  render(<MaintenancePage />)
  expect(await screen.findByText('VLM_API_KEY · 配置未就绪')).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('VLM 端点 URL'), { target: { value: 'https://mock.example/v1' } })
  fireEvent.change(screen.getByLabelText('VLM 模型'), { target: { value: 'mock-vision' } })
  await userEvent.click(screen.getByRole('button', { name: '保存 VLM 设置' }))
  await screen.findByText('VLM_API_KEY · 配置就绪')
  expect(save).toHaveBeenCalledWith(expect.objectContaining({ vlm_base_url: 'https://mock.example/v1', vlm_model: 'mock-vision', auto_process_on_upload: false }))
  expect(Object.keys(save.mock.calls[0][0]).join(',')).not.toMatch(/key|resolved/i)
})

it('uses the frozen real paths and skips table_zone when no region is selected', async () => {
  client.setMockMode(false)
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}', { status: 202 }))
  const search = { windows: [{ center_sec: 32, radius_sec: 90, label: '测试' }], whistle_detector: 'auto' }
  const refine = { event_ids: ['event-1'], possession_detector: 'auto', reporting_end_detector: 'auto', use_vlm: false, pre_roll_sec: 12, post_roll_sec: 8, auto_clip: true }
  await client.api.targetedWhistleSearch('m1', search)
  await client.api.refineBoundaries('m1', refine)
  expect(fetch).toHaveBeenNthCalledWith(1, '/api/media/m1/targeted-whistle-search', expect.objectContaining({ method: 'POST', body: JSON.stringify(search) }))
  expect(fetch).toHaveBeenNthCalledWith(2, '/api/media/m1/refine-boundaries', expect.objectContaining({ method: 'POST', body: JSON.stringify(refine) }))
})

it('simulates configured VLM and attributes a later manual edit only to the changed end', async () => {
  vi.useFakeTimers()
  try {
    const { resolved: _resolved, ...defaults } = await client.api.pipelineDefaults()
    await client.api.savePipelineDefaults({ ...defaults, vlm_base_url: 'https://mock.example/v1', vlm_model: 'mock-vision' })
    const found = await client.api.targetedWhistleSearch('media-1', { windows: [{ center_sec: 24, radius_sec: 2, label: '' }], whistle_detector: 'auto' })
    const event = found.items[0]
    await client.api.refineBoundaries('media-1', { event_ids: [event.id], possession_detector: 'auto', reporting_end_detector: 'auto', use_vlm: true, pre_roll_sec: 12, post_roll_sec: 8, auto_clip: false })
    await act(async () => vi.advanceTimersByTimeAsync(400))
    const [refined] = (await client.api.events('media-1', { run_id: found.run.id })).items
    expect(refined.end_source).toBe('vlm_reporting')
    const patched = await client.api.updateEvent(event.id, { suggested_end_sec: 29 })
    expect(patched).toMatchObject({ start_source: 'ai_possession', end_source: 'manual' })
  } finally { vi.useRealTimers() }
})
