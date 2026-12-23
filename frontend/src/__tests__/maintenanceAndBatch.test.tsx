import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import { api, setMockMode } from '../api'
import { resetMockData } from '../api/mockData'
import ProVideoPlayer from '../components/ProVideoPlayer'
import ScoresheetLightbox from '../components/ScoresheetLightbox'

beforeEach(() => { resetMockData(); setMockMode(true) })
const page = (url: string) => render(<MemoryRouter initialEntries={[url]}><App /></MemoryRouter>)

it('changes playback rate, pauses for frame steps, and loops without intercepting inputs', async () => {
  function Fixture() {
    const ref = useRef<HTMLVideoElement>(null)
    return <><input aria-label="判罚笔记" /><ProVideoPlayer src="/demo.mp4" videoRef={ref} fps={25} segment={[2, 4]} /></>
  }
  const { container } = render(<Fixture />)
  const video = container.querySelector('video')!
  const pause = vi.spyOn(video, 'pause')
  Object.defineProperty(video, 'duration', { value: 12 })
  await userEvent.selectOptions(screen.getByLabelText('倍速'), '0.25')
  expect(video.playbackRate).toBe(0.25)
  video.currentTime = 3
  fireEvent.keyDown(document.body, { key: '.' })
  expect(pause).toHaveBeenCalled()
  expect(video.currentTime).toBeCloseTo(3.04)
  fireEvent.keyDown(document.body, { key: ',' })
  expect(video.currentTime).toBeCloseTo(3)
  const input = screen.getByLabelText('判罚笔记')
  input.focus()
  fireEvent.keyDown(input, { key: '.' })
  fireEvent.keyDown(input, { key: 'l' })
  expect(video.currentTime).toBeCloseTo(3)
  const loop = screen.getByRole('button', { name: '片段循环 (L)' })
  expect(loop).toHaveAttribute('aria-pressed', 'false')
  fireEvent.keyDown(document.body, { key: 'L' })
  expect(loop).toHaveAttribute('aria-pressed', 'true')
  Object.defineProperty(video, 'paused', { value: false })
  video.currentTime = 4
  fireEvent.timeUpdate(video)
  expect(video.currentTime).toBe(2)
})

it('opens the scoresheet lightbox, zooms with wheel and controls, then closes via dialog Escape', async () => {
  const close = vi.fn()
  render(<ScoresheetLightbox src="/sheet.png" title="技术记录表" onClose={close} />)
  const dialog = screen.getByRole('dialog', { name: '技术记录表' })
  const image = within(dialog).getByRole('img')
  expect(dialog).toHaveAttribute('open')
  fireEvent.wheel(image, { deltaY: -120 })
  expect(within(dialog).getByText('125%')).toBeVisible()
  await userEvent.click(within(dialog).getByRole('button', { name: '放大' }))
  expect(within(dialog).getByText('150%')).toBeVisible()
  await userEvent.click(within(dialog).getByRole('button', { name: '重置' }))
  expect(within(dialog).getByText('100%')).toBeVisible()
  fireEvent(dialog, new Event('cancel', { cancelable: true }))
  expect(close).toHaveBeenCalledOnce()
})

it('updates selected reviews, appends tags, and only deletes after confirmation', async () => {
  const initial = (await api.search()).items
  const clipId = initial[0].clip.id
  const review = await api.review(clipId)
  const user = userEvent.setup()
  page('/reviews')
  await user.click(await screen.findByRole('checkbox', { name: '全选当前页' }))
  await user.click(screen.getByRole('button', { name: '标为已复盘' }))
  await screen.findByText(`已更新 ${initial.length} 条复盘`)
  expect((await api.review(clipId)).review_status).toBe('reviewed')
  await user.click((await screen.findAllByRole('checkbox', { name: /勾选片段/ }))[0])
  await user.click(screen.getByRole('button', { name: '批量加标签' }))
  const tagDialog = screen.getByRole('dialog', { name: '批量追加标签' })
  await user.click(within(tagDialog).getByRole('button', { name: '阻挡' }))
  await user.click(within(tagDialog).getByRole('button', { name: '追加标签' }))
  await screen.findByText('已更新 1 条复盘')
  const updated = await api.review(clipId)
  expect(updated.tag_ids).toEqual(expect.arrayContaining(review.tag_ids))
  expect(updated.tags.some(tag => tag.name === '阻挡')).toBe(true)
  expect(updated.revision_count).toBe(review.revision_count + 2)

  await user.click((await screen.findAllByRole('checkbox', { name: /勾选片段/ }))[0])
  await user.click(screen.getByRole('button', { name: '批量删除' }))
  const dialog = screen.getByRole('dialog', { name: '批量删除片段' })
  expect(within(dialog).getByRole('button', { name: '取消' })).toHaveFocus()
  await user.click(within(dialog).getByRole('button', { name: '取消' }))
  expect((await api.search()).total).toBe(initial.length)
  await user.click(screen.getByRole('button', { name: '批量删除' }))
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: '确认删除' }))
  await screen.findByText('已删除 1 条，0 条已不存在')
  expect((await api.search()).total).toBe(initial.length - 1)
})

it('previews maintenance operations before applying them and refreshes the storage data', async () => {
  const user = userEvent.setup()
  page('/maintenance')
  await screen.findByText('比赛占用排行')
  expect(screen.getAllByText('未安装', { exact: false })).toHaveLength(4)
  await user.click(screen.getByRole('button', { name: '预览孤儿文件' }))
  await screen.findByText(/mock-unindexed/)
  await user.click(screen.getByRole('button', { name: '清理预览中的文件' }))
  const clean = screen.getByRole('dialog', { name: '确认清理孤儿文件' })
  expect(within(clean).getByRole('button', { name: '取消' })).toHaveFocus()
  expect((await api.orphans()).items).toHaveLength(1)
  await user.click(within(clean).getByRole('button', { name: '确认删除' }))
  await screen.findByText(/已清理 1 个文件/)
  expect((await api.orphans()).items).toHaveLength(0)

  const importButton = screen.getByRole('button', { name: '正式导入' })
  const before = (await api.matches()).total
  expect(importButton).toBeDisabled()
  await user.click(screen.getByRole('button', { name: /预演检查/ }))
  await screen.findByText('待迁预览')
  expect((await api.matches()).total).toBe(before)
  fireEvent.change(screen.getByLabelText('旧资料库 data 目录'), { target: { value: 'D:/different/data' } })
  expect(importButton).toBeDisabled()
  await user.click(screen.getByRole('button', { name: /预演检查/ }))
  await waitFor(() => expect(importButton).toBeEnabled())
  await user.click(importButton)
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: '确认导入' }))
  await screen.findByText('导入结果')
  expect((await api.matches()).total).toBe(before + 1)

  fireEvent.change(screen.getByLabelText('备份目标空目录'), { target: { value: 'D:/mock-copy' } })
  await user.click(screen.getByRole('button', { name: '创建完整备份' }))
  await screen.findByText(/完整性 ok/)
})

it('sends frozen batch and maintenance request paths and multipart names in real mode', async () => {
  setMockMode(false)
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}'))
  const review = { clip_ids: ['c1'], review_status: 'reviewed', call_result: null, add_tag_ids: ['t1'], remove_tag_ids: [] } as const
  const requests = [
    [() => api.batchReview({ ...review, clip_ids: ['c1'], add_tag_ids: ['t1'], remove_tag_ids: [] }), '/api/reviews/batch', review],
    [() => api.batchDeleteClips(['c1']), '/api/clips/batch-delete', { clip_ids: ['c1'] }],
    [api.storageSummary, '/api/system/storage-summary'],
    [() => api.backupFull('D:/empty', false), '/api/system/backup-full', { target_dir: 'D:/empty', include_files: false }],
    [api.orphans, '/api/system/orphans'],
    [() => api.cleanOrphans(['clips/a.mp4']), '/api/system/orphans/clean', { confirm: true, relative_paths: ['clips/a.mp4'] }],
    [api.models, '/api/system/models'],
    [() => api.legacyImport('D:/legacy', true), '/api/system/legacy-import', { legacy_dir: 'D:/legacy', dry_run: true }],
  ] as const
  for (const [send, path, body] of requests) {
    await send()
    expect(fetch).toHaveBeenLastCalledWith(path, expect.objectContaining({ ...(body ? { method: 'POST', body: JSON.stringify(body) } : {}) }))
  }
  const model = new File(['model'], 'model.onnx')
  const meta = new File(['{}'], 'model.meta.json')
  await api.uploadModel('ced_tiny.onnx', model, meta)
  const [path, init] = fetch.mock.lastCall!
  expect(path).toBe('/api/system/models/upload')
  expect(init?.method).toBe('POST')
  expect(init?.headers).not.toHaveProperty('Content-Type')
  const form = init?.body as FormData
  expect(form.get('slot')).toBe('ced_tiny.onnx')
  expect(form.get('model_file')).toBe(model)
  expect(form.get('meta_file')).toBe(meta)
})
