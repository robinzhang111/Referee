import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, exportReviewPackage, setMockMode } from '../api'
import { mockExportPackage, resetMockData } from '../api/mockData'
import ReviewDrawer from '../components/ReviewDrawer'
import ReviewLibraryPage from '../pages/ReviewLibraryPage'

beforeEach(() => { resetMockData(); setMockMode(true) })
afterEach(() => { vi.restoreAllMocks(); setMockMode(true) })

it('recuts in place, reloads the player and preserves both the review draft and saved history', async () => {
  const clip = (await api.clips('match-1')).items[0]
  const review = await api.review(clip.id)
  const history = await api.revisions(clip.id)
  const onSaved = vi.fn()
  const { container } = render(<ReviewDrawer clip={clip} onClose={() => {}} onSaved={onSaved} />)
  const notes = await screen.findByLabelText('复盘笔记')
  fireEvent.change(notes, { target: { value: '还未保存的新笔记' } })
  const player = container.querySelector('video')!
  const oldSrc = player.getAttribute('src')
  await userEvent.click(screen.getByText('微调起止时间重切'))
  fireEvent.change(screen.getByLabelText('重切起点（秒）'), { target: { value: '11' } })
  fireEvent.change(screen.getByLabelText('重切终点（秒）'), { target: { value: '28' } })
  fireEvent.change(screen.getByLabelText('片段标题'), { target: { value: '新的标题' } })
  await userEvent.click(screen.getByRole('button', { name: '重新截取' }))
  await screen.findByText('片段已重新截取')
  expect(player.getAttribute('src')).not.toBe(oldSrc)
  expect(player.getAttribute('src')).toContain('#t=11,28')
  expect(container.querySelector('.clip-thumbnail img')?.getAttribute('src')).toContain('/court.svg?v=')
  expect(onSaved).toHaveBeenCalledOnce()
  expect(notes).toHaveValue('还未保存的新笔记')
  expect(await api.review(clip.id)).toEqual(review)
  expect(await api.revisions(clip.id)).toEqual(history)
  expect(await api.clip(clip.id)).toMatchObject({ start_sec: 11, end_sec: 28, title: '新的标题' })
})

it('downloads the teaching package from the library with the active filters and no pagination', async () => {
  setMockMode(false)
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}'))
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe('复盘教学包.zip')
    const url = new URL(this.href)
    expect(url.pathname).toBe('/api/export/package')
    expect(Object.fromEntries(url.searchParams)).toEqual({ q: '关键哨', call_result: 'correct', start_source: 'fallback' })
  })
  vi.spyOn(api, 'matches').mockResolvedValue({ items: [], total: 0 })
  vi.spyOn(api, 'referees').mockResolvedValue({ items: [] })
  vi.spyOn(api, 'tags').mockResolvedValue({ groups: [] })
  vi.spyOn(api, 'search').mockResolvedValue({ items: [], total: 0, page: 1, page_size: 12 })
  render(<MemoryRouter><ReviewLibraryPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText('复盘关键词'), { target: { value: '关键哨' } })
  fireEvent.change(screen.getByLabelText('判罚结论'), { target: { value: 'correct' } })
  fireEvent.change(screen.getByLabelText('起点来源'), { target: { value: 'fallback' } })
  await userEvent.click(screen.getByRole('button', { name: '导出教学包 (.zip)' }))
  await waitFor(() => expect(download).toHaveBeenCalledOnce())
})

it('builds a filtered mock ZIP with a demo MP4 and UTF-8 BOM CSV', async () => {
  const demo = new Uint8Array([0, 0, 0, 8, 102, 116, 121, 112])
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(demo))
  const zip = await mockExportPackage({ tag_id: 'tag-0-1', match_id: 'match-1' })
  expect(zip.type).toBe('application/zip')
  const raw = await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = reject
    reader.readAsArrayBuffer(zip)
  })
  const bytes = new DataView(raw), entries = new Map<string, Uint8Array>()
  const decoder = new TextDecoder()
  let cursor = 0
  while (bytes.getUint32(cursor, true) === 0x04034b50) {
    const nameLength = bytes.getUint16(cursor + 26, true)
    const bodyLength = bytes.getUint32(cursor + 18, true)
    const name = decoder.decode(raw.slice(cursor + 30, cursor + 30 + nameLength))
    const start = cursor + 30 + nameLength
    entries.set(name, new Uint8Array(raw.slice(start, start + bodyLength)))
    cursor = start + bodyLength
  }
  expect(bytes.getUint32(cursor, true)).toBe(0x02014b50)
  expect(bytes.getUint32(bytes.byteLength - 22, true)).toBe(0x06054b50)
  const rows = JSON.parse(decoder.decode(entries.get('reviews.json')))
  expect(rows).toHaveLength(1)
  expect(entries.get(rows[0].clip_filename)).toEqual(demo)
  expect(Array.from(entries.get('reviews.csv')!.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf])
  expect(decoder.decode(entries.get('README.txt'))).toContain('合成演示源视频')
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  await exportReviewPackage({ tag_id: 'tag-0-1' })
  expect(download).toHaveBeenCalledOnce()
})
