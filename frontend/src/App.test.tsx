import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { App } from './App'

const healthy = () => new Response(JSON.stringify({ status: 'ok', service: 'fsm-api' }), {
  headers: { 'content-type': 'application/json' },
})

describe('API connectivity', () => {
  it('shows pending then confirms a valid API response', async () => {
    let resolve!: (response: Response) => void
    const fetchMock = vi.fn(() => new Promise<Response>((done) => { resolve = done }))
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)
    expect(screen.getByRole('button')).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('正在检查')
    await act(async () => resolve(healthy()))
    expect(screen.getByRole('status')).toHaveTextContent('API 已连接')
    expect(fetchMock).toHaveBeenCalledWith('/api/health', expect.objectContaining({ signal: expect.any(AbortSignal) }))
    expect(screen.getByRole('button')).toBeEnabled()
  })

  it('allows recovery after a network failure', async () => {
    const fetchMock = vi.fn().mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce(healthy())
    vi.stubGlobal('fetch', fetchMock)
    render(<App />)
    const retry = await screen.findByRole('button', { name: '重试连接' })
    expect(screen.getByRole('status')).toHaveTextContent('API 连接失败')
    await userEvent.click(retry)
    expect(await screen.findByText('API 已连接')).toBeVisible()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it.each([
    ['HTTP failure', () => new Response('unavailable', { status: 503 })],
    ['incorrect payload', () => new Response(JSON.stringify({ status: 'ok', service: 'another-api' }))],
    ['non-JSON payload', () => new Response('<html>fallback</html>')],
  ])('does not report a healthy service for %s', async (_label, response) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response()))
    render(<App />)
    expect(await screen.findByRole('button', { name: '重试连接' })).toBeEnabled()
    expect(screen.getByRole('status')).toHaveTextContent('API 连接失败')
  })

  it('aborts a stalled request after five seconds', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn((_url, options: RequestInit) => new Promise((_resolve, reject) => {
      options.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    })))
    render(<App />)
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(screen.getByRole('status')).toHaveTextContent('API 连接失败')
    expect(screen.getByText(/请求超时/)).toBeVisible()
    expect(screen.getByRole('button')).toBeEnabled()
  })
})
