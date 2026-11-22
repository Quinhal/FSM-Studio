import { describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './client'

describe('same-origin JSON client', () => {
  it('sends cookie credentials and JSON fields without storing a password', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ authenticated: true })))
    vi.stubGlobal('fetch', fetcher)
    expect(await api.login('password')).toEqual({ authenticated: true })
    expect(fetcher).toHaveBeenCalledWith('/api/auth/login', expect.objectContaining({ method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: '{"password":"password"}', signal: expect.any(AbortSignal) }))
  })
  it('encodes path identifiers and sends expected_version only for Undo', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'not_found', message: '不存在' } }), { status: 404 }))
    vi.stubGlobal('fetch', fetcher)
    await expect(api.undo('a/b?', 3)).rejects.toMatchObject({ status: 404, code: 'not_found', message: '不存在' })
    expect(fetcher).toHaveBeenCalledWith('/api/simulations/a%2Fb%3F/undo', expect.objectContaining({ body: '{"expected_version":3}' }))
  })
  it.each(['<html>fallback</html>', '{"authenticated":"yes"}', '{}'])('rejects malformed success without inventing state: %s', async body => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body)))
    await expect(api.me()).rejects.toBeInstanceOf(ApiError)
  })
  it('rejects structurally incomplete model and trace data', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(() => Promise.resolve(new Response('{"trace_id":"t","version":1}'))))
    await expect(api.getTrace('t')).rejects.toMatchObject({ code: 'invalid_response' })
    await expect(api.getModel('m')).rejects.toMatchObject({ code: 'invalid_response' })
  })
  it('uses 215s for generation, 80s for review, and aborts stalled requests', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn((_url, options: RequestInit) => new Promise((_resolve, reject) => {
      options.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    })))
    const generated = expect(api.generate('规则', 'natural_language')).rejects.toMatchObject({ code: 'timeout' })
    await vi.advanceTimersByTimeAsync(214999)
    expect(vi.getTimerCount()).toBe(1)
    await vi.advanceTimersByTimeAsync(1); await generated
    const reviewed = expect(api.review('t', 1)).rejects.toMatchObject({ code: 'timeout' })
    await vi.advanceTimersByTimeAsync(80000); await reviewed
    expect(vi.getTimerCount()).toBe(0)
  })
  it('reports timeout when headers arrived but the JSON body stalls', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn((_url, options: RequestInit) => Promise.resolve({
      status: 200, ok: true,
      json: () => new Promise((_resolve, reject) => options.signal?.addEventListener('abort',
        () => reject(new DOMException('Aborted', 'AbortError')))),
    })))
    const result = expect(api.me()).rejects.toMatchObject({ code: 'timeout' })
    await vi.advanceTimersByTimeAsync(10000)
    await result
  })
})
