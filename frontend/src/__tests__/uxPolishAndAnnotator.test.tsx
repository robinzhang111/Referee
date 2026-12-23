import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { api, setMockMode } from '../api'
import { resetMockData } from '../api/mockData'
import { applyUiScale } from '../uiScale'

afterEach(() => {
  vi.restoreAllMocks()
  window.localStorage.clear()
  resetMockData()
  setMockMode(true)
})

describe('M8 UX polish, report links, and keyframe annotator', () => {
  it('shows dismissible onboarding guide, direct match card CTAs, and moves Mock switch to Maintenance', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/matches']}><App /></MemoryRouter>)

    // Topbar no longer contains Mock 模式 switch
    expect(screen.queryByRole('switch')).toBeNull()

    // Onboarding strip visible and dismissible
    expect(screen.getByLabelText('三步快速上手引导')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: /知道了，不再提示/ }))
    expect(screen.queryByLabelText('三步快速上手引导')).toBeNull()
    expect(window.localStorage.getItem('referee_review_guide_dismissed')).toBe('1')

    // Match cards expose direct 去截片 and 去复盘 links
    const clipLinks = await screen.findAllByRole('link', { name: '去截片' })
    expect(clipLinks.length).toBeGreaterThan(0)
    expect(clipLinks[0].getAttribute('href')).toContain('/workbench?match_id=')
    const reviewLinks = screen.getAllByRole('link', { name: '去复盘' })
    expect(reviewLinks[0].getAttribute('href')).toContain('/reviews?match_id=')

    // Navigate to Maintenance and verify Mock switch is present there
    await user.click(screen.getByRole('link', { name: '系统维护' }))
    expect(await screen.findByText('开发者与联调选项')).toBeTruthy()
    expect(screen.getByRole('switch')).toBeTruthy()
  })

  it('exposes printable HTML/PDF report links on MatchDetailPage and ReviewLibraryPage', async () => {
    setMockMode(true)
    const first = render(<MemoryRouter initialEntries={['/matches/match-1']}><App /></MemoryRouter>)
    const matchReport = await screen.findByRole('link', { name: /复盘报告 \(HTML\/PDF\)/ })
    expect(matchReport.getAttribute('href')).toBe('/api/matches/match-1/report')
    first.unmount()

    render(<MemoryRouter initialEntries={['/reviews?match_id=match-1']}><App /></MemoryRouter>)
    const libReport = await screen.findByRole('link', { name: /导出复盘报告/ })
    expect(libReport.getAttribute('href')).toContain('/api/export/report')
    expect(libReport.getAttribute('href')).toContain('match_id=match-1')
  })

  it('shows AI-first workbench primary action, collapses advanced technical panels by default, and passes sensitivity when expanded', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    const searchSpy = vi.spyOn(api, 'targetedWhistleSearch')
    const startSpy = vi.spyOn(api, 'startRun')

    render(<MemoryRouter initialEntries={['/workbench?match_id=match-1']}><App /></MemoryRouter>)

    // Primary AI auto-clip action visible immediately; targeted/advanced/technical hints hidden by default
    const autoClipBtn = await screen.findByRole('button', { name: '一键 AI 自动识别并截片' })
    expect(autoClipBtn).toBeTruthy()
    expect(screen.queryByText(/VLM_API_KEY/)).toBeNull()
    expect(screen.queryByLabelText('记忆时间与备注')).toBeNull()
    expect(screen.getByRole('tab', { name: /已生成片段/ }).getAttribute('aria-selected')).toBe('true')

    // Click primary AI button triggers full auto-clip run and wait for completion
    await user.click(autoClipBtn)
    await waitFor(() => expect(startSpy).toHaveBeenCalledWith('media-1', expect.objectContaining({ run_type: 'full', auto_clip: true })))
    await screen.findByText(/模拟检测完成 · 100%/, {}, { timeout: 2500 })

    // Expand targeted search panel on demand, pass sensitivity, and auto-switch to candidates tab
    await user.click(screen.getByRole('button', { name: '按记忆时间找片' }))
    const textarea = await screen.findByLabelText('记忆时间与备注')
    await user.type(textarea, '00:24 拉人')
    await user.selectOptions(screen.getByLabelText('哨声灵敏度'), 'sensitive')
    await user.click(screen.getByRole('button', { name: '秒级搜附近哨声' }))

    await waitFor(() => expect(searchSpy).toHaveBeenCalled())
    expect(searchSpy.mock.calls[0][1].sensitivity).toBe('sensitive')
    expect(screen.getByRole('tab', { name: /哨声候选/ }).getAttribute('aria-selected')).toBe('true')

    // Test I/O keyboard shortcuts and immediate open-review button after creating clip
    const startInput = screen.getByLabelText('起点（秒）') as HTMLInputElement
    fireEvent.keyDown(window, { key: 'i' })
    expect(Number(startInput.value)).toBeGreaterThanOrEqual(0)

    await user.click(screen.getByRole('button', { name: /生成片段/ }))
    const openReviewBtn = await screen.findByRole('button', { name: '立即打开复盘' })
    await user.click(openReviewBtn)
    expect(await screen.findByRole('button', { name: /定格标注当前帧/ })).toBeTruthy()
  })

  it('annotates and deletes keyframes in ReviewDrawer and supports save-and-next navigation', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/reviews']}><App /></MemoryRouter>)

    const playButtons = await screen.findAllByRole('button', { name: /播放复盘/ })
    expect(playButtons.length).toBeGreaterThanOrEqual(2)
    await user.click(playButtons[0])

    // Open keyframe annotator, draw, add caption, and save
    const annotateBtn = await screen.findByRole('button', { name: /定格标注当前帧/ })
    await user.click(annotateBtn)
    expect(screen.getByLabelText('关键帧标注画布')).toBeTruthy()
    await user.type(screen.getByLabelText('标注说明（可选）'), '防守拉人手部接触')
    await user.click(screen.getByRole('button', { name: '保存标注帧' }))

    expect(await screen.findByText('防守拉人手部接触')).toBeTruthy()
    // Delete the saved keyframe
    const deleteKfBtn = screen.getByRole('button', { name: /删除标注帧/ })
    await user.click(deleteKfBtn)
    await waitFor(() => expect(screen.queryByText('防守拉人手部接触')).toBeNull())

    // Save and advance to next clip
    const saveNextBtn = screen.getByRole('button', { name: '保存并下一条' })
    await user.click(saveNextBtn)
    await waitFor(() => expect(screen.getByText(/片段复盘 ·/)).toBeTruthy())
  })

  it('links a local large video without copying and supports one-click +-2s quick recut in ReviewDrawer', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    const linkSpy = vi.spyOn(api, 'linkMedia')
    const recutSpy = vi.spyOn(api, 'recutClip')

    const first = render(<MemoryRouter initialEntries={['/matches/match-1']}><App /></MemoryRouter>)
    await user.click(await screen.findByRole('button', { name: /关联本机大视频（免复制）/ }))
    await user.type(screen.getByLabelText('本机文件路径'), '"D:\\Videos\\WCBA_4K.mp4"')
    await user.click(screen.getByRole('button', { name: '确认直连' }))

    await waitFor(() => expect(linkSpy).toHaveBeenCalledWith('match-1', expect.objectContaining({ source_path: '"D:\\Videos\\WCBA_4K.mp4"' })))
    expect(await screen.findByText('本机直连')).toBeTruthy()
    expect(screen.getByText('WCBA_4K.mp4')).toBeTruthy()
    first.unmount()

    render(<MemoryRouter initialEntries={['/reviews']}><App /></MemoryRouter>)
    const playButtons = await screen.findAllByRole('button', { name: /播放复盘/ })
    await user.click(playButtons[0])
    await user.click(await screen.findByRole('button', { name: '开头提前 2 秒' }))
    await waitFor(() => expect(recutSpy).toHaveBeenCalledWith('clip-0-0', expect.objectContaining({ start_sec: 10, end_sec: 27 })))
    expect(await screen.findByText('片段已重新截取')).toBeTruthy()
  })

  it('supports collapsible sidebar, expandable AI ProcessBar, ReviewLibrary facet chips, and wide-screen uiScale', async () => {
    setMockMode(true)
    const user = userEvent.setup()

    // 1. Sidebar collapse + persistence
    const first = render(<MemoryRouter initialEntries={['/matches']}><App /></MemoryRouter>)
    const collapseBtn = screen.getByRole('button', { name: '收起左侧导航' })
    expect(collapseBtn.getAttribute('aria-expanded')).toBe('true')
    await user.click(collapseBtn)
    expect(screen.getByRole('button', { name: '展开左侧导航' }).getAttribute('aria-expanded')).toBe('false')
    expect(window.localStorage.getItem('referee_review_sidebar_collapsed')).toBe('1')
    first.unmount()

    // 2. Workbench ProcessBar appears after AI auto-clip and expands step details
    const second = render(<MemoryRouter initialEntries={['/workbench?match_id=match-1']}><App /></MemoryRouter>)
    await user.click(await screen.findByRole('button', { name: '一键 AI 自动识别并截片' }))
    const processBtn = await screen.findByRole('button', { name: /AI 识别与截片已完成/ }, { timeout: 2500 })
    await user.click(processBtn)
    expect(screen.getByText('哨声识别')).toBeTruthy()
    expect(screen.getByText('回合起止定界')).toBeTruthy()
    second.unmount()

    // 3. ReviewLibrary facet chips with real counts filter clips on click
    render(<MemoryRouter initialEntries={['/reviews']}><App /></MemoryRouter>)
    const facetBar = await screen.findByRole('group', { name: '快捷筛选' })
    const flaggedChip = facetBar.querySelector('button:nth-child(3)') as HTMLButtonElement
    expect(flaggedChip.textContent).toContain('重点关注')
    await user.click(flaggedChip)
    await waitFor(() => expect(flaggedChip.className).toContain('active'))

    // 4. uiScale scales smoothly on wide low-DPI displays
    const prevWidth = window.innerWidth
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 2560 })
    expect(applyUiScale()).toBe(1.25)
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: prevWidth })
    applyUiScale()
  })

  it('supports native local file browse button and whistle dataset export panel', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    const firstMatch = render(<MemoryRouter initialEntries={['/matches/match-1']}><App /></MemoryRouter>)

    await user.click(await screen.findByRole('button', { name: /关联本机大视频（免复制）/ }))
    await user.click(screen.getByRole('button', { name: /浏览本机视频/ }))
    const input = await screen.findByLabelText(/本机文件路径/) as HTMLInputElement
    await waitFor(() => expect(input.value).toContain('模拟弹窗选中_WCBA全场.mp4'))
    await user.click(screen.getByRole('button', { name: '确认直连' }))
    expect(await screen.findByText(/已免复制直连「模拟弹窗选中_WCBA全场.mp4」/)).toBeInTheDocument()
    firstMatch.unmount()

    render(<MemoryRouter initialEntries={['/maintenance']}><App /></MemoryRouter>)
    expect(await screen.findByText('哨声模型自进化（导出微调包）')).toBeInTheDocument()
    expect(await screen.findByText(/可导出场次/)).toBeInTheDocument()
  })

  it('supports whole-card selection, locate whistle, merge/batch-dismiss clipped candidates, friendly boundary labels, and fixed referee positions', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    const wb = render(<MemoryRouter initialEntries={['/workbench?match_id=match-1&media_id=media-1']}><App /></MemoryRouter>)

    await user.click(await screen.findByRole('tab', { name: /哨声候选/ }))
    // Friendly labels replace technical jargon
    expect(await screen.findAllByText(/默认提前截取|AI 识别球权起点/)).not.toHaveLength(0)

    // Whole card click selects & highlights, and locate whistle button works
    const locateButtons = await screen.findAllByRole('button', { name: /定位哨声/ })
    expect(locateButtons.length).toBeGreaterThan(0)
    await user.click(locateButtons[0])
    expect(document.querySelector('.candidate.selected')).not.toBeNull()

    // Clipped candidates can be checked and merged into 1 clip
    const boxes = screen.getAllByRole('checkbox', { name: /勾选哨声/ }).filter(el => !(el as HTMLInputElement).disabled)
    expect(boxes.length).toBeGreaterThanOrEqual(2)
    await user.click(boxes[0])
    await user.click(boxes[1])
    await user.click(screen.getByRole('button', { name: /合并为 1 片/ }))
    expect(await screen.findByText(/已将 2 声连续哨声合并为 1 个片段/)).toBeInTheDocument()

    // Open ReviewDrawer and verify fixed referee position options
    const reviewBtns = await screen.findAllByRole('button', { name: '播放与复盘' })
    await user.click(reviewBtns[0])
    const refSelect = await screen.findByLabelText('吹哨裁判') as HTMLSelectElement
    const optionTexts = Array.from(refSelect.options).map(o => o.textContent)
    expect(optionTexts).toEqual(expect.arrayContaining(['未指定', '前导裁判', '追踪裁判', '中央裁判']))
    wb.unmount()
  })
})
