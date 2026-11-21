export interface HealthResponse {
  status: 'ok'
  service: 'fsm-api'
}

export async function getHealth(signal: AbortSignal): Promise<HealthResponse> {
  const response = await fetch('/api/health', {
    signal,
    headers: { Accept: 'application/json' },
    cache: 'no-store',
  })
  if (!response.ok) throw new Error(`服务返回 HTTP ${response.status}`)
  const body: unknown = await response.json()
  if (
    typeof body !== 'object' || body === null ||
    !('status' in body) || body.status !== 'ok' ||
    !('service' in body) || body.service !== 'fsm-api'
  ) {
    throw new Error('健康检查响应格式不正确')
  }
  return { status: 'ok', service: 'fsm-api' }
}
