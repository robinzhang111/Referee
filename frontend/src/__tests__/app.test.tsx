import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import MatchFormModal from '../components/MatchFormModal'
import WaveformTimeline, { clampRange } from '../components/WaveformTimeline'
import TagPicker from '../components/TagPicker'
import { api, setMockMode, subscribeRun, useMockMode } from '../api'
import { builtinTags, mockExport, resetMockData } from '../api/mockData'
import { fetchRequest, queryString } from '../api/client'
import { ConfirmDialog } from '../components/ui'
import type { WhistleEventOut } from '../types/api'
import { StrictMode } from 'react'

beforeEach(() => { resetMockData(); setMockMode(true) })
const renderApp = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

describe('比赛表单与防误删', () => {
  it('5v5 切为 3v3 清空 U2，恢复 5v5 不恢复旧姓名，提交仅包含契约字段', async () => {
    const user = userEvent.setup(), saved = vi.fn(), spy = vi.spyOn(api, 'updateMatch')
    const match = (await api.matches()).items[0]
    render(<MatchFormModal match={match} onClose={() => {}} onSaved={saved} />)
    expect(screen.getByLabelText('U2 裁判')).toHaveValue('王启')
    await user.selectOptions(screen.getByLabelText('赛制'), '3v3')
    expect(screen.queryByLabelText('U2 裁判')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('赛制'), '5v5')
    expect(screen.getByLabelText('U2 裁判')).toHaveValue('')
    await user.selectOptions(screen.getByLabelText('赛制'), '3v3')
    await user.click(screen.getByRole('button', { name: '保存比赛' }))
    await waitFor(() => expect(saved).toHaveBeenCalledOnce())
    const payload = spy.mock.calls[0][1]
    expect(payload.officials).not.toHaveProperty('U2'); expect(payload).not.toHaveProperty('id'); expect(payload).not.toHaveProperty('created_at')
  })
  it('删除确认默认聚焦取消，取消不会删除', async () => {
    const onConfirm = vi.fn(), onCancel = vi.fn()
    render(<ConfirmDialog title="删除片段" description="确认删除？" onConfirm={onConfirm} onCancel={onCancel} />)
    expect(screen.getByRole('button', { name: '取消' })).toHaveFocus()
    await userEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(onCancel).toHaveBeenCalledOnce(); expect(onConfirm).not.toHaveBeenCalled()
  })
})

describe('波形时间轴', () => {
  const event: WhistleEventOut = { id: 'e', run_id: 'r', media_id: 'm', source: 'auto', whistle_time_sec: 24, confidence: .9, suggested_start_sec: 12, suggested_end_sec: 27, end_source: 'fallback', end_offset_sec: 3, start_source: 'fallback', status: 'pending', evidence: {}, clip_id: null, created_at: '' }
  it('点击哨声选择事件；点击波形定位；拖动和键盘微调区间', () => {
    const onSelect = vi.fn(), onSeek = vi.fn(), onRangeChange = vi.fn()
    render(<WaveformTimeline waveform={null} duration={180} events={[event]} currentTime={0} selectedId="e" start={12} end={27} onSelect={onSelect} onSeek={onSeek} onRangeChange={onRangeChange} />)
    fireEvent.click(screen.getByRole('button', { name: '选择哨声 00:24.0' })); expect(onSelect).toHaveBeenCalledWith(event)
    const canvas = screen.getByLabelText('点击波形跳转播放位置'), track = canvas.parentElement!
    vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 900 } as DOMRect)
    fireEvent.click(canvas, { clientX: 450 }); expect(onSeek).toHaveBeenCalledWith(90)
    fireEvent.keyDown(screen.getByRole('slider', { name: '片段起点' }), { key: 'ArrowRight' })
    expect(onRangeChange).toHaveBeenLastCalledWith(12.1, 27)
    fireEvent.pointerDown(screen.getByRole('slider', { name: '片段终点' }), { pointerId: 1, clientX: 135 })
    fireEvent.pointerMove(track, { pointerId: 1, clientX: 200 })
    fireEvent.pointerUp(track, { pointerId: 1, clientX: 200 })
    expect(onRangeChange).toHaveBeenLastCalledWith(12, 40)
  })
  it('限制负时间、越界与反转区间', () => {
    expect(clampRange(-4, 300, 180)).toEqual([0, 180])
    expect(clampRange(179.9, 50, 180)).toEqual([179.9, 180])
    expect(clampRange(NaN, NaN, 180)).toEqual([0, 180])
  })
})

describe('标签与复盘', () => {
  it('18+11 标签均可多选，自定义标签创建后选中', async () => {
    const { groups } = await api.tags(), changed = vi.fn(), created = vi.fn()
    const { rerender } = render(<TagPicker groups={groups} value={[]} onChange={changed} onCreated={created} />)
    expect(groups.map(g => g.tags.length)).toEqual([18, 11])
    await userEvent.click(screen.getByRole('button', { name: '拉人' }))
    expect(changed).toHaveBeenLastCalledWith([builtinTags[0].id])
    rerender(<TagPicker groups={groups} value={[builtinTags[0].id]} onChange={changed} onCreated={created} />)
    await userEvent.click(screen.getByRole('button', { name: '带球走' }))
    expect(changed).toHaveBeenLastCalledWith([builtinTags[0].id, builtinTags[18].id])
    await userEvent.type(screen.getByLabelText('自定义标签名称'), '关键回合')
    await userEvent.click(screen.getByRole('button', { name: '添加标签' }))
    await waitFor(() => expect(created).toHaveBeenCalledOnce())
    expect((await api.tags()).groups.find(g => g.group_name === '自定义')?.tags[0].name).toBe('关键回合')
  })
  it('组合筛选按关键词、大类、小类、裁判、状态、判罚、来源生效，重置后恢复', async () => {
    renderApp('/reviews')
    await screen.findAllByRole('button', { name: '播放复盘 Q1 带球走判罚' })
    await userEvent.selectOptions(screen.getByLabelText('标签大类'), '违例')
    await userEvent.selectOptions(screen.getByLabelText('具体标签'), builtinTags[18].id)
    await userEvent.selectOptions(screen.getByLabelText('吹哨裁判'), 'ref-2')
    await userEvent.selectOptions(screen.getByLabelText('复盘状态'), 'flagged')
    await userEvent.selectOptions(screen.getByLabelText('判罚结论'), 'discuss')
    await userEvent.selectOptions(screen.getByLabelText('起点来源'), 'fallback')
    await userEvent.type(screen.getByLabelText('复盘关键词'), '中枢脚')
    await waitFor(() => expect(screen.getAllByRole('button', { name: /播放复盘/ })).toHaveLength(1))
    expect(screen.queryByRole('button', { name: '播放复盘 Q1 拉人判罚' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '重置筛选' }))
    await waitFor(() => expect(screen.getAllByRole('button', { name: /播放复盘/ })).toHaveLength(6))
  })
  it('编辑复盘保存后检索与修订历史同步', async () => {
    renderApp('/reviews')
    const cards = await screen.findAllByRole('button', { name: '播放复盘 Q1 拉人判罚' })
    await userEvent.click(cards[0])
    const drawer = await screen.findByRole('dialog')
    const summary = await within(drawer).findByLabelText('复盘摘要')
    await userEvent.clear(summary); await userEvent.type(summary, '接触点观察清楚')
    await userEvent.click(within(drawer).getByRole('button', { name: '保存复盘' }))
    await within(drawer).findByText('已保存并追加修订记录')
    expect((await api.review('clip-0-0')).revision_count).toBe(2)
    expect((await api.search({ q: '接触点观察清楚' })).total).toBe(1)
  })
})

describe('Mock 工作台闭环', () => {
  it('StrictMode 媒体元数据加载后仍保留工作台，快捷键不干扰输入框', async () => {
    const { container } = render(<StrictMode><MemoryRouter initialEntries={['/workbench']}><App /></MemoryRouter></StrictMode>)
    await screen.findByRole('button', { name: '一键 AI 自动识别并截片' })
    const video = container.querySelector('video')!
    Object.defineProperty(video, 'duration', { configurable: true, value: 180 })
    fireEvent.loadedMetadata(video)
    expect(screen.getByRole('heading', { name: '截片工作台' })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(video.currentTime).toBe(0.5)
    const title = screen.getByLabelText('片段标题')
    fireEvent.keyDown(title, { key: 'ArrowRight' })
    expect(video.currentTime).toBe(0.5)
    fireEvent.keyDown(window, { key: 'm' })
    await waitFor(async () => expect((await api.events('media-1')).items.some(e => e.source === 'manual')).toBe(true))
  })
  it('候选预播、微调后标记 manual、忽略与批量截片', async () => {
    renderApp('/workbench?match_id=match-1&media_id=media-1')
    await userEvent.click(await screen.findByRole('tab', { name: /哨声候选/ }))
    await userEvent.click(await screen.findByRole('button', { name: '选择哨声 01:32.0' }))
    expect(screen.getByLabelText('起点（秒）')).toHaveValue(80)
    fireEvent.change(screen.getByLabelText('起点（秒）'), { target: { value: '81.5' } })
    await userEvent.click(screen.getByRole('button', { name: '保存并确认' }))
    await waitFor(async () => expect((await api.events('media-1')).items.find(e => e.id === 'event-0-2')?.start_source).toBe('manual'))
    const pending = await screen.findByRole('checkbox', { name: '勾选哨声 01:32.0' })
    await userEvent.click(pending)
    await userEvent.click(screen.getByRole('button', { name: '批量生成 (1)' }))
    await waitFor(async () => expect((await api.clips('match-1')).items).toHaveLength(3))
    const ignores = screen.getAllByRole('button', { name: '忽略误报' })
    await userEvent.click(ignores[0])
    await waitFor(async () => expect((await api.events('media-1')).items.some(e => e.status === 'dismissed')).toBe(true))
  })
  it('检测进度完成后生成独立批次，不覆盖旧结果；取消订阅可清理定时器', async () => {
    vi.useFakeTimers()
    try {
      const original = (await api.events('media-1')).items
      const run = await api.startRun('media-1', { run_type: 'full', whistle_detector: 'baseline_narrowband', possession_detector: 'fallback_window', params: { pre_roll_sec: 8, post_roll_sec: 2 } })
      const progress = vi.fn(), stop = subscribeRun(run.id, progress, vi.fn())
      await vi.advanceTimersByTimeAsync(1800)
      expect(progress).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'completed', progress: 1 }))
      expect((await api.events('media-1', { run_id: run.id })).items).toHaveLength(5)
      expect((await api.events('media-1', { run_id: 'run-1' })).items).toEqual(original)
      stop(); expect(vi.getTimerCount()).toBe(0)
    } finally { vi.useRealTimers() }
  })
  it('人工标哨、单条截片、删除后可重新生成', async () => {
    const event = await api.markWhistle('media-1', { whistle_time_sec: 60, suggested_start_sec: 48, suggested_end_sec: 63, end_offset_sec: 3 })
    expect(event.start_source).toBe('manual')
    const clip = await api.createClip({ match_id: 'match-1', media_id: 'media-1', whistle_event_id: event.id, title: '人工标哨', start_sec: 48, end_sec: 63 })
    expect((await api.events('media-1')).items.find(e => e.id === event.id)?.clip_id).toBe(clip.id)
    await api.deleteClip(clip.id)
    expect((await api.events('media-1')).items.find(e => e.id === event.id)?.clip_id).toBeNull()
  })
})

describe('接口边界', () => {
  it('真实 fetch 传递契约路径、JSON 与错误详情，处理 204 和断网', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: '裁判员已关联比赛' }), { status: 409 }))
    await expect(fetchRequest('/referees/r1', { method: 'DELETE' })).rejects.toThrow('裁判员已关联比赛')
    expect(fetchMock).toHaveBeenLastCalledWith('/api/referees/r1', expect.objectContaining({ method: 'DELETE' }))
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))
    await expect(fetchRequest('/clips/c1', { method: 'DELETE' })).resolves.toBeUndefined()
    fetchMock.mockRejectedValueOnce(new TypeError('offline'))
    await expect(fetchRequest('/health')).rejects.toThrow('无法连接 API')
    expect(queryString({ q: '掩护 & 走步', tag_id: '', page: 2 })).toBe('?q=%E6%8E%A9%E6%8A%A4+%26+%E8%B5%B0%E6%AD%A5&page=2')
  })
  it('模式切换立即生效并持久化，真实模式不会回退到 Mock', async () => {
    function Mode() { return <span>{String(useMockMode())}</span> }
    render(<Mode />); expect(screen.getByText('true')).toBeInTheDocument()
    act(() => setMockMode(false)); expect(screen.getByText('false')).toBeInTheDocument()
    expect(localStorage.getItem('referee-review-mock')).toBe('0')
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new Error('offline'))
    await expect(api.matches()).rejects.toThrow('无法连接 API')
  })
  it('关联裁判不可删除、内置标签不可删除、导出包含 BOM 与笔记', async () => {
    await expect(api.deleteReferee('ref-1')).rejects.toThrow('关联比赛')
    await expect(api.deleteTag(builtinTags[0].id)).rejects.toThrow('内置标签')
    const blob = mockExport('csv', { match_id: 'match-1', review_status: 'flagged' })
    const contents = await new Promise<string>(resolve => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsText(blob) })
    expect(contents).toContain('中枢脚判定需讨论'); expect(contents).not.toContain('观察位置合理')
    const bytes = await new Promise<ArrayBuffer>(resolve => { const reader = new FileReader(); reader.onload = () => resolve(reader.result as ArrayBuffer); reader.readAsArrayBuffer(blob) })
    expect([...new Uint8Array(bytes).slice(0, 3)]).toEqual([239, 187, 191])
  })
})
