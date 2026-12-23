import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import App from '../App'
import { setMockMode } from '../api'

afterEach(() => {
  window.localStorage.clear()
  delete document.documentElement.dataset.theme
})

describe('Hudl/Synergy Studio theme toggle', () => {
  it('defaults to dark-cinema theme, toggles to light mode, and persists across reload', async () => {
    setMockMode(true)
    const user = userEvent.setup()
    const first = render(<MemoryRouter initialEntries={['/matches']}><App /></MemoryRouter>)

    expect(document.documentElement.dataset.theme).toBe('dark')
    const toggleToLight = screen.getByRole('button', { name: '切换浅色模式' })
    await user.click(toggleToLight)

    expect(document.documentElement.dataset.theme).toBe('light')
    expect(window.localStorage.getItem('referee_review_theme')).toBe('light')
    expect(screen.getByRole('button', { name: '切换深色模式' })).toBeTruthy()
    first.unmount()

    render(<MemoryRouter initialEntries={['/matches']}><App /></MemoryRouter>)
    expect(document.documentElement.dataset.theme).toBe('light')
    await user.click(screen.getByRole('button', { name: '切换深色模式' }))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(window.localStorage.getItem('referee_review_theme')).toBe('dark')
  })
})
