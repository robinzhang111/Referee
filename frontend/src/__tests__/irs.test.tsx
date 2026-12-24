import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { setMockMode } from '../api'
import { emitMockLiveEvent, resetMockLiveState } from '../api/live'
import { resetMockData } from '../api/mockData'
import type { LiveClipOut } from '../types/api'

function makeClip(id: string, title: string, whistleSec: number): LiveClipOut {
  return {
    id,
    match_id: 'live-match-1',
    media_id: 'live-media-1',
    whistle_event_id: `evt-${id}`,
    title,
    start_sec: Math.max(0, whistleSec - 15),
    end_sec: whistleSec + 3,
    status: 'ready',
    created_at: new Date().toISOString(),
    filename: `${id}.mp4`,
    stream_url: `/${id}.mp4`,
    download_url: `/${id}.mp4`,
    thumbnail_url: '/court.svg',
    review: null,
    whistle_time_sec: whistleSec,
    confidence: 0.91,
    is_manual_trigger: false,
  }
}

beforeEach(() => {
  resetMockData()
  resetMockLiveState()
  setMockMode(true)
})

const renderIrs = () => render(<MemoryRouter initialEntries={['/irs']}><App /></MemoryRouter>)

describe('实时 IRS 极速触控大屏 (/irs)', () => {
  it('启动监听后收到 SSE clip_ready 自动切到最新片段；研判锁定后新哨不打断，返回实时监控恢复最新', async () => {
    const user = userEvent.setup()
    renderIrs()

    await screen.findByRole('button', { name: '开始实时监听' })
    await user.click(screen.getByRole('button', { name: '开始实时监听' }))
    await screen.findByText('实时监控中')

    // First whistle arrives while unlocked -> auto switches
    act(() => {
      emitMockLiveEvent({ type: 'clip_ready', data: makeClip('c1', '第1声哨', 20) })
    })
    await screen.findByText(/第1声哨 · 置信度 91%/)

    // Referee taps 0.5x slow-motion -> engages Review Lock
    await user.click(screen.getByRole('button', { name: '0.50x' }))
    await screen.findByText(/研判锁定中/)

    // Second whistle arrives while locked -> MUST NOT interrupt current clip
    act(() => {
      emitMockLiveEvent({ type: 'clip_ready', data: makeClip('c2', '第2声哨', 45) })
    })
    expect(screen.getByText(/第1声哨 · 置信度 91%/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /新哨声已入库（\+1）/ })).toBeInTheDocument()

    // Click "返回实时监控" -> unlocks and switches to latest clip c2
    await user.click(screen.getByRole('button', { name: '返回实时监控' }))
    await screen.findByText(/第2声哨 · 置信度 91%/)
    expect(screen.queryByText(/研判锁定中/)).not.toBeInTheDocument()
  })

  it('支持 2x 局部放大、逐帧微调、上下声切换与误报一键删留难负样本', async () => {
    const user = userEvent.setup()
    renderIrs()

    await user.click(await screen.findByRole('button', { name: '开始实时监听' }))
    act(() => {
      emitMockLiveEvent({ type: 'clip_ready', data: makeClip('c1', '哨声A', 20) })
      emitMockLiveEvent({ type: 'clip_ready', data: makeClip('c2', '哨声B', 42) })
    })
    await screen.findByText(/哨声B · 置信度 91%/)

    // 2x zoom engages lock and sets data-zoom="2"
    await user.click(screen.getByRole('button', { name: '2x 放大' }))
    expect(document.querySelector('.irs-video-transform')).toHaveAttribute('data-zoom', '2')
    expect(screen.getByText(/研判锁定中/)).toBeInTheDocument()

    // Step frame & scrub
    await user.click(screen.getByRole('button', { name: '下一帧' }))
    fireEvent.change(screen.getByLabelText('回放进度条'), { target: { value: '5' } })

    // Navigate to older whistle ("上一声哨")
    await user.click(screen.getByRole('button', { name: '上一声哨' }))
    await screen.findByText(/哨声A · 置信度 91%/)

    // Dismiss false-positive clip -> removes it & displays hard-negative retention notice
    await user.click(screen.getByRole('button', { name: '误报一键删' }))
    await waitFor(() => {
      expect(screen.getByText('已删除误报并保留难负样本音频')).toBeInTheDocument()
    })
    expect(screen.queryByText(/哨声A · 置信度 91%/)).not.toBeInTheDocument()
    expect(screen.getByText(/哨声B · 置信度 91%/)).toBeInTheDocument()
  })
})
