import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import ReviewDrawer from '../components/ReviewDrawer'
import { api, clipThumbnailURL, clipURL, setMockMode, subscribeRun } from '../api'
import { resetMockData } from '../api/mockData'
import type { ClipOut, ReviewOut, RunProgress } from '../types/api'

beforeEach(() => { resetMockData(); setMockMode(true) })
afterEach(() => vi.unstubAllGlobals())
const renderApp = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

class TestEventSource {
  static instances: TestEventSource[] = []
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: (() => void) | null = null
  close = vi.fn()
  constructor(public url: string) { TestEventSource.instances.push(this) }
  emit(status: RunProgress['status']) { this.onmessage?.(new MessageEvent('message', { data: JSON.stringify({ status, progress: 1, message: status, events_count: 3 }) })) }
}

describe('波次 2 复盘与媒体契约', () => {
  it('优先播放后端 stream_url，缺省时回退契约路径', async () => {
    const clip = (await api.clips('match-1')).items[0]
    setMockMode(false)
    expect(clipURL({ ...clip, stream_url: '/custom/stream' })).toBe('/custom/stream')
    expect(clipURL(clip)).toBe(`/api/clips/${clip.id}/stream`)
    expect(clipThumbnailURL({ ...clip, thumbnail_url: '/custom/thumb.jpg' })).toBe('/custom/thumb.jpg')
    expect(clipThumbnailURL(clip)).toBe(`/api/clips/${clip.id}/thumbnail`)
  })

  it.each([200, 404])('未保存的复盘响应 %s 可编辑并首次保存', async status => {
    const clip = (await api.clips('match-1')).items[0], tags = await api.tags(), refs = await api.referees()
    const review: ReviewOut = { id: '', clip_id: clip.id, review_status: 'unreviewed', call_result: '', whistle_referee_id: null, whistle_referee_name: null, summary: '', notes: '', tag_ids: [], tags: [], revision_count: 0, updated_at: '' }
    setMockMode(false)
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
      const path = String(input)
      if (path.endsWith('/review')) return new Response(JSON.stringify(status === 404 ? { detail: '尚无复盘' } : review), { status })
      if (path.endsWith('/revisions')) return new Response(JSON.stringify({ items: [] }))
      if (path.endsWith('/tags')) return new Response(JSON.stringify(tags))
      if (path.endsWith('/referees')) return new Response(JSON.stringify(refs))
      throw new Error(`未预期请求 ${path}`)
    })
    const saved = vi.spyOn(api, 'saveReview').mockResolvedValue({ ...review, id: 'review-new', revision_count: 1 })
    render(<ReviewDrawer clip={clip} onClose={() => {}} onSaved={() => {}} />)
    expect(await screen.findByLabelText('复盘摘要')).toHaveValue('')
    expect(screen.getByLabelText('复盘状态')).toHaveValue('unreviewed')
    await userEvent.type(screen.getByLabelText('复盘摘要'), '首次复盘')
    fireEvent.keyDown(screen.getByLabelText('复盘摘要'), { key: 's', ctrlKey: true })
    await screen.findByText('已保存并追加修订记录')
    expect(saved).toHaveBeenCalledWith(clip.id, expect.objectContaining({ summary: '首次复盘', call_result: '' }))
    expect(fetchMock).toHaveBeenCalledWith(`/api/clips/${clip.id}/review`, expect.anything())
  })

  it('复盘读取的 500 错误保留错误提示', async () => {
    setMockMode(false)
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ detail: '复盘服务故障' }), { status: 500 }))
    await expect(api.review('c1')).rejects.toThrow('复盘服务故障')
  })
})

describe('高频复盘快捷键', () => {
  it('J/↓ 与 K/↑ 按当前结果顺序切换，在首尾停止，卸载后清理监听', async () => {
    const { unmount } = renderApp('/reviews')
    await screen.findAllByRole('button', { name: /播放复盘/ })
    await userEvent.selectOptions(screen.getByLabelText('比赛'), 'match-1')
    await waitFor(() => expect(screen.getAllByRole('button', { name: /播放复盘/ })).toHaveLength(2))
    fireEvent.keyDown(screen.getByLabelText('复盘关键词'), { key: 'j' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'j' })
    let drawer = await screen.findByRole('dialog', { name: '片段复盘 · Q1 拉人判罚' })
    await within(drawer).findByLabelText('复盘摘要')
    fireEvent.keyDown(drawer, { key: 'ArrowUp' })
    expect(screen.getByRole('dialog')).toHaveAccessibleName('片段复盘 · Q1 拉人判罚')
    fireEvent.keyDown(drawer, { key: 'ArrowDown' })
    drawer = await screen.findByRole('dialog', { name: '片段复盘 · Q1 带球走判罚' })
    await within(drawer).findByLabelText('复盘摘要')
    fireEvent.keyDown(drawer, { key: 'k' })
    drawer = await screen.findByRole('dialog', { name: '片段复盘 · Q1 拉人判罚' })
    await within(drawer).findByLabelText('复盘摘要')
    fireEvent.keyDown(drawer, { key: 'J' })
    await waitFor(() => expect(screen.getByRole('dialog')).toHaveAccessibleName('片段复盘 · Q1 带球走判罚'))
    drawer = screen.getByRole('dialog')
    await within(drawer).findByLabelText('复盘摘要')
    fireEvent.keyDown(drawer, { key: 'ArrowDown' })
    expect(screen.getByRole('dialog')).toHaveAccessibleName('片段复盘 · Q1 带球走判罚')
    unmount()
    fireEvent.keyDown(window, { key: 'j' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('数字设置全部判罚，空格播放/暂停，文本和内容编辑区域隔离，Ctrl+S 保存', async () => {
    const { container } = renderApp('/reviews')
    await userEvent.click((await screen.findAllByRole('button', { name: '播放复盘 Q1 拉人判罚' }))[0])
    const drawer = screen.getByRole('dialog'), summary = await within(drawer).findByLabelText('复盘摘要')
    const select = within(drawer).getByLabelText('判罚结论')
    for (const [index, result] of ['correct', 'missed', 'incorrect', 'discuss'].entries()) {
      fireEvent.keyDown(drawer, { key: String(index + 1) }); expect(select).toHaveValue(result)
    }
    const video = container.querySelector('video')!
    vi.mocked(video.play).mockClear(); vi.mocked(video.pause).mockClear()
    fireEvent.keyDown(drawer, { key: ' ', code: 'Space' }); expect(video.play).toHaveBeenCalledOnce()
    Object.defineProperty(video, 'paused', { configurable: true, value: false })
    fireEvent.keyDown(drawer, { key: ' ', code: 'Space' }); expect(video.pause).toHaveBeenCalledOnce()
    for (const input of [summary, within(drawer).getByLabelText('复盘笔记'), select]) {
      fireEvent.keyDown(input, { key: '1' }); fireEvent.keyDown(input, { key: 'j' }); fireEvent.keyDown(input, { key: ' ', code: 'Space' })
    }
    const editable = document.createElement('div'); editable.setAttribute('contenteditable', ''); drawer.append(editable)
    fireEvent.keyDown(editable, { key: '1' }); fireEvent.keyDown(editable, { key: 'ArrowDown' }); editable.remove()
    expect(select).toHaveValue('discuss'); expect(video.play).toHaveBeenCalledOnce()
    expect(drawer).toHaveAccessibleName('片段复盘 · Q1 拉人判罚')
    await userEvent.clear(summary); await userEvent.type(summary, '快捷键复盘')
    const saved = vi.spyOn(api, 'saveReview')
    const key = new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true })
    act(() => { summary.dispatchEvent(key); summary.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true })) })
    expect(key.defaultPrevented).toBe(true)
    await within(drawer).findByText('已保存并追加修订记录')
    expect(saved).toHaveBeenCalledOnce()
    expect(saved).toHaveBeenCalledWith('clip-0-0', expect.objectContaining({ call_result: 'discuss', summary: '快捷键复盘' }))
    await userEvent.click(within(drawer).getByText('快捷键提示'))
    expect(within(drawer).getByText(/Ctrl\+S/)).toBeVisible()
  })
})

describe('候选过滤与缩略图', () => {
  it('四种筛选与全选按可见待处理候选生效，筛选变化清除隐藏选择', async () => {
    const items = (await api.events('media-1')).items
    vi.spyOn(api, 'events').mockResolvedValue({ items: [...items.map((e, i) => ({ ...e, start_source: i === 2 ? 'ai_possession' as const : i === 4 ? 'manual' as const : 'fallback' as const, status: i === 3 ? 'confirmed' as const : e.status })), { ...items[4], id: 'ignored', whistle_time_sec: 170, status: 'dismissed' }] })
    const batch = vi.spyOn(api, 'batchClips')
    renderApp('/workbench?match_id=match-1&media_id=media-1')
    await userEvent.click(await screen.findByRole('tab', { name: /哨声候选/ }))
    await screen.findByRole('checkbox', { name: '勾选哨声 01:32.0' })
    const filter = screen.getByLabelText('候选筛选')
    await userEvent.selectOptions(filter, 'ai_possession')
    expect(screen.queryByRole('checkbox', { name: '勾选哨声 02:06.0' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: '全选待处理候选' }))
    expect(screen.getByRole('button', { name: '批量生成 (1)' })).toBeEnabled()
    await userEvent.selectOptions(filter, 'fallback')
    expect(screen.getByRole('button', { name: '批量生成 (0)' })).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: '勾选哨声 00:24.0' })).toBeEnabled()
    await userEvent.click(screen.getByRole('checkbox', { name: '全选待处理候选' }))
    await userEvent.click(screen.getByRole('button', { name: '批量生成 (1)' }))
    await waitFor(() => expect(batch).toHaveBeenCalledWith('media-1', ['event-0-3']))
    await userEvent.selectOptions(filter, 'pending')
    expect(screen.getAllByRole('checkbox', { name: /勾选哨声/ })).toHaveLength(2)
    await userEvent.selectOptions(filter, 'all')
    expect(screen.getByRole('checkbox', { name: '勾选哨声 02:50.0' })).toBeDisabled()
    await userEvent.click(screen.getByRole('checkbox', { name: '全选待处理候选' }))
    expect(screen.getByText('取消全选')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: '全选待处理候选' }))
    expect(screen.getByRole('button', { name: '批量生成 (0)' })).toBeDisabled()
  })

  it('工作台已生成片段显示缩略图，失败后回退图标', async () => {
    renderApp('/workbench')
    const section = await screen.findByRole('tabpanel', { name: '已生成片段' })
    await waitFor(() => expect(section.querySelectorAll('img')).toHaveLength(2))
    const images = section.querySelectorAll('img')
    expect(images).toHaveLength(2)
    fireEvent.error(images[0])
    expect(section.querySelectorAll('img')).toHaveLength(1)
    expect(section.querySelector('.clip-thumbnail-placeholder')).toBeInTheDocument()
  })

  it('复盘卡片优先使用 thumbnail_url', async () => {
    const result = await api.search()
    vi.spyOn(api, 'search').mockResolvedValue({ ...result, items: [{ ...result.items[0], clip: { ...result.items[0].clip, thumbnail_url: '/custom/thumb.jpg' } }] })
    const { container } = renderApp('/reviews')
    await screen.findByRole('button', { name: '播放复盘 Q1 拉人判罚' })
    expect(container.querySelector('.clip-preview img')).toHaveAttribute('src', '/custom/thumb.jpg')
  })
})

describe('真实 SSE 连接收尾', () => {
  beforeEach(() => { TestEventSource.instances = []; vi.stubGlobal('EventSource', TestEventSource) })
  it.each(['completed', 'failed'] as const)('%s 在通知前关闭连接，忽略迟到消息，取消订阅幂等', status => {
    setMockMode(false)
    const message = vi.fn(() => expect(source.close).toHaveBeenCalledOnce()), error = vi.fn()
    const stop = subscribeRun('r1', message, error), source = TestEventSource.instances[0]
    expect(source.url).toBe('/api/analysis-runs/r1/events-stream')
    const lateMessage = source.onmessage!, lateError = source.onerror!
    source.emit(status)
    lateMessage(new MessageEvent('message', { data: JSON.stringify({ status: 'running' }) })); lateError()
    stop()
    expect(message).toHaveBeenCalledOnce(); expect(error).not.toHaveBeenCalled(); expect(source.close).toHaveBeenCalledOnce()
  })

  it.each(['completed', 'failed', 'unmount', 'disconnect'] as const)('工作台处理 %s，刷新或清理连接且不循环重连', async status => {
    const [matches, media, events, runs, detectors, waveform, clips] = await Promise.all([api.matches(), api.media('match-1'), api.events('media-1'), api.runs('media-1'), api.detectors(), api.waveform('media-1'), api.clips('match-1')])
    vi.spyOn(api, 'matches').mockResolvedValue(matches); vi.spyOn(api, 'media').mockResolvedValue(media)
    const eventSpy = vi.spyOn(api, 'events').mockResolvedValue(events)
    const runSpy = vi.spyOn(api, 'runs').mockResolvedValueOnce({ items: [{ ...runs.items[0], status: 'running' }] }).mockResolvedValue({ items: [{ ...runs.items[0], status: status === 'completed' || status === 'failed' ? status : 'running' }] })
    vi.spyOn(api, 'detectors').mockResolvedValue(detectors); vi.spyOn(api, 'waveform').mockResolvedValue(waveform); vi.spyOn(api, 'clips').mockResolvedValue(clips)
    vi.spyOn(api, 'health').mockResolvedValue({ status: 'ok', db_ready: true, version: 'test' })
    setMockMode(false)
    const { unmount } = renderApp('/workbench')
    await waitFor(() => expect(TestEventSource.instances).toHaveLength(1))
    const source = TestEventSource.instances[0]
    if (status === 'unmount') unmount()
    else if (status === 'disconnect') {
      act(() => source.onerror?.())
      await screen.findByText('任务进度连接中断，可重新加载任务查看状态。')
      expect(eventSpy).toHaveBeenCalledTimes(1); expect(runSpy).toHaveBeenCalledTimes(1)
    } else {
      act(() => source.emit(status))
      await waitFor(() => expect(eventSpy).toHaveBeenCalledTimes(2))
      await waitFor(() => expect(runSpy).toHaveBeenCalledTimes(2))
    }
    expect(source.close).toHaveBeenCalledOnce(); expect(TestEventSource.instances).toHaveLength(1)
    unmount(); expect(source.close).toHaveBeenCalledOnce()
  })

  it('取消订阅在任务仍运行时关闭连接；非法数据和断连均关闭', () => {
    setMockMode(false)
    const error = vi.fn(), stop = subscribeRun('r1', vi.fn(), error), source = TestEventSource.instances[0]
    stop(); expect(source.close).toHaveBeenCalledOnce()
    subscribeRun('r2', vi.fn(), error)
    const invalid = TestEventSource.instances[1]
    invalid.onmessage?.(new MessageEvent('message', { data: 'invalid' }))
    expect(invalid.close).toHaveBeenCalledOnce(); expect(error).toHaveBeenCalledWith(expect.stringContaining('无法解析'))
    subscribeRun('r3', vi.fn(), error)
    const disconnected = TestEventSource.instances[2]
    disconnected.onerror?.()
    expect(disconnected.close).toHaveBeenCalledOnce(); expect(error).toHaveBeenCalledWith(expect.stringContaining('连接中断'))
  })
})
