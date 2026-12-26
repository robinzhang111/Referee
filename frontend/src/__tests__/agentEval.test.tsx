import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { setMockMode } from '../api'
import { resetMockData } from '../api/mockData'

beforeEach(() => {
  resetMockData()
  setMockMode(true)
})

const renderApp = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

describe('Agent 评测台与自进化看板 (/agent-eval)', () => {
  it('展示左侧导航入口、A/B 指标对比、并支持触发 PROMOTED 与 REJECTED 准入门禁', async () => {
    const user = userEvent.setup()
    renderApp('/agent-eval')

    expect(screen.getByRole('link', { name: 'Agent 评测台' })).toBeInTheDocument()
    await screen.findByText('高帧率 + 规则增强策略 A/B 回归')
    expect(screen.getAllByText('已晋级 PROMOTED').length).toBeGreaterThan(0)

    // 触发一次故意退化的策略（RAG Top-K = 0）验证防退化门禁拦截
    const topKInput = screen.getByLabelText('候选 RAG Top-K')
    await user.clear(topKInput)
    await user.type(topKInput, '0')
    await user.click(screen.getByRole('button', { name: /运行 Harness 自进化评测/ }))

    await waitFor(() => expect(screen.getAllByText('已拦截 REJECTED').length).toBeGreaterThan(0))
    expect(screen.getByText(/关键回归退化明细/)).toBeInTheDocument()
  })

  it('Badcase 聚类归因支持按失败模式筛选并一键跳转到对应 Trace 透视', async () => {
    const user = userEvent.setup()
    renderApp('/agent-eval')

    await screen.findByText('高帧率 + 规则增强策略 A/B 回归')
    await user.click(screen.getByRole('tab', { name: /Badcase 聚类归因/ }))

    await screen.findByText('Badcase 归因明细（2 条）')
    await user.click(screen.getByRole('button', { name: /起点边界漂移/ }))
    await waitFor(() => expect(screen.getByText('Badcase 归因明细（1 条）')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: /查看关联 Trace/ }))
    await waitFor(() => expect(screen.getByRole('tab', { name: /Agent Trace 透视/ })).toHaveAttribute('aria-selected', 'true'))
    await screen.findByText(/Tool Calling 执行时间轴/)
    expect(screen.getAllByText(/FIBA-25/).length).toBeGreaterThan(0)
  })

  it('Agent Trace 透视页支持一键触发快速研判并展示 4 步工具链', async () => {
    const user = userEvent.setup()
    renderApp('/agent-eval')

    await user.click(screen.getByRole('tab', { name: /Agent Trace 透视/ }))
    await screen.findByText(/Tool Calling 执行时间轴/)

    await user.click(screen.getByRole('button', { name: /触发研判/ }))
    await waitFor(() => expect(screen.getByText(/Tool Calling 执行时间轴（4 步）/)).toBeInTheDocument())
    expect(screen.getByText('get_whistle_acoustic_meta')).toBeInTheDocument()
    expect(screen.getByText('search_fiba_rules')).toBeInTheDocument()
  })

  it('复盘抽屉支持运行多模态 Agent 辅助研判并一键采纳到复盘表单', async () => {
    const user = userEvent.setup()
    renderApp('/reviews')

    const cards = await screen.findAllByRole('button', { name: '播放复盘 Q1 拉人判罚' })
    await user.click(cards[0])

    const analyzeBtn = await screen.findByRole('button', { name: /运行多模态 Agent 辅助研判/ })
    await user.click(analyzeBtn)

    await screen.findByText(/Agent 辅助研判：/)
    await user.click(screen.getByRole('button', { name: '采纳建议到复盘' }))
    expect((screen.getByLabelText('复盘摘要') as HTMLInputElement).value).toContain('Agent 置信度')
  })
})
