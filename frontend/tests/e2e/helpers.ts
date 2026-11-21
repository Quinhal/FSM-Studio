import { expect, type APIRequestContext, type Page, type Response } from '@playwright/test'
import type { InputType, ModelDetail, ModelList, ModelVersion, Trace } from '../../src/types/api'

export const password = 'e2e-shared-password'
export const dummyProviderKey = 'dummy-e2e-provider-key-not-secret'
export const providerURL = `http://127.0.0.1:${process.env.FSM_E2E_PROVIDER_PORT ?? '18768'}`
export const secureURL = `https://127.0.0.1:${process.env.FSM_E2E_HTTPS_PORT ?? '18766'}`

export interface ProviderCall {
  messages: { role: string; content: string }[]
  temperature: number
  max_tokens: number
  stream: boolean
  response_format?: { type: string }
}

export async function scenario(request: APIRequestContext, value: string) {
  const response = await request.post(`${providerURL}/__e2e/config`, { data: { scenario: value } })
  expect(response.ok()).toBeTruthy()
}

export async function providerCalls(request: APIRequestContext): Promise<ProviderCall[]> {
  const response = await request.get(`${providerURL}/__e2e/calls`)
  expect(response.ok()).toBeTruthy()
  return (await response.json()).calls as ProviderCall[]
}

export async function ready(page: Page) {
  await expect(page.locator('.operation-status')).toHaveText('工作台已就绪')
}

export async function login(page: Page, url = '/') {
  await page.goto(url)
  await page.getByLabel('共享口令').fill(password)
  const response = page.waitForResponse(matches('POST', '/api/auth/login'))
  await page.getByRole('button', { name: '进入工作台', exact: true }).click()
  expect((await response).status()).toBe(200)
  await expect(page.getByRole('button', { name: '退出登录', exact: true })).toBeVisible()
  await ready(page)
}

export function matches(method: string, path: string) {
  return (response: Response) => response.request().method() === method && new URL(response.url()).pathname === path
}

export async function act<T>(page: Page, path: string, action: () => Promise<unknown>, status = 200): Promise<T> {
  const pending = page.waitForResponse(matches('POST', path))
  await action()
  const response = await pending
  expect(response.status(), `${path}: ${await response.text()}`).toBe(status)
  const data = await response.json() as T
  await ready(page)
  return data
}

export async function compose(page: Page, text: string, type: InputType = 'natural_language') {
  await page.getByRole('button', { name: '＋ 新建模型', exact: true }).click()
  await page.getByLabel('输入方式').selectOption(type)
  await page.getByLabel('场景规则').fill(text)
}

export async function generate(page: Page, text = '密码连续输错三次锁定，之前输对则登录。', type: InputType = 'natural_language') {
  await compose(page, text, type)
  const model = await act<ModelDetail>(page, '/api/fsm/models', () =>
    page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 201)
  await expect(page.getByRole('heading', { name: latest(model).document.scene_name, exact: true })).toBeVisible()
  return model
}

export function latest(model: ModelDetail): ModelVersion {
  const version = model.versions.find(item => item.id === model.latest_version_id)
  expect(version).toBeDefined()
  return version!
}

export async function confirm(page: Page, model: ModelDetail) {
  await page.getByLabel('我已核对状态与转移规则').check()
  if (latest(model).document.ambiguities.length) {
    await page.getByLabel('明确接受当前全部剩余默认假设').check()
  }
  const confirmed = await act<ModelDetail>(page, `/api/fsm/models/${model.id}/confirm`, () =>
    page.getByRole('button', { name: '确认此版本，允许推演', exact: true }).click())
  expect(latest(confirmed).status).toBe('confirmed')
  return confirmed
}

export async function start(page: Page) {
  return act<Trace>(page, '/api/simulations', () =>
    page.getByRole('button', { name: '开始推演', exact: true }).click(), 201)
}

export async function step(page: Page, trace: Trace, label: string) {
  return act<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
    page.getByRole('button', { name: new RegExp(`^${label} `) }).click())
}

export async function undo(page: Page, trace: Trace) {
  return act<Trace>(page, `/api/simulations/${trace.trace_id}/undo`, () =>
    page.getByRole('button', { name: '撤销上一步（Undo）', exact: true }).click())
}

export async function assertTrace(page: Page, trace: Trace, label: string) {
  const response = await page.request.get(`/api/traces/${trace.trace_id}`)
  expect(response.status()).toBe(200)
  expect(await response.json()).toEqual(trace)
  const selection = await page.evaluate(() => JSON.parse(localStorage.getItem('fsm-studio-selection') ?? 'null') as { modelId: string; traceId: string } | null)
  expect(selection?.traceId).toBe(trace.trace_id)
  expect(selection?.modelId).toBeTruthy()
  const modelResponse = await page.request.get(`/api/fsm/models/${encodeURIComponent(selection!.modelId)}?version_limit=100`)
  expect(modelResponse.status()).toBe(200)
  const model = await modelResponse.json() as ModelDetail
  const version = model.versions.find(item => item.id === trace.model_version_id)
  expect(version, '轨迹必须绑定到可查询的真实模型版本').toBeDefined()
  const stateLabels = new Map(version!.document.states.map(item => [item.id, item.label]))
  const eventLabels = new Map(version!.document.events.map(item => [item.id, item.label]))
  expect(stateLabels.get(trace.current_state)).toBe(label)
  await expect(page.locator('.current-state code')).toHaveText(trace.current_state)
  await expect(page.locator('.current-state strong')).toHaveText(label)
  await expect(page.locator('.fsm-node--active')).toHaveCount(1)
  await expect(page.locator('.fsm-node--active strong')).toHaveText(label)
  const entries = page.locator('.trace-list > li')
  await expect(entries).toHaveCount(trace.trace_logs.length)
  for (const [index, log] of trace.trace_logs.entries()) {
    const entry = entries.nth(index)
    expect(stateLabels.has(log.source)).toBe(true)
    expect(stateLabels.has(log.target)).toBe(true)
    await expect(entry.locator('.step-index')).toHaveText(String(log.step))
    await expect(entry.locator('.trace-route')).toHaveText(`${stateLabels.get(log.source)} → ${stateLabels.get(log.target)}`)
    await expect(entry.locator('small')).toHaveText(eventLabels.get(log.event) ?? log.event)
    await expect(entry.locator('.trace-outcome')).toHaveText(log.status === 'ACCEPTED' ? '通过' : '拦截')
    if (log.status === 'REJECTED') {
      await expect(entry.locator('p')).toHaveText('已拦截：当前状态未定义此事件，状态保持不变。')
    } else {
      await expect(entry.locator('p')).toHaveCount(0)
    }
  }
}

export async function listModels(page: Page): Promise<ModelList> {
  const response = await page.request.get('/api/fsm/models')
  expect(response.status()).toBe(200)
  return response.json() as Promise<ModelList>
}

export function reviewSnapshot(call: ProviderCall): Trace {
  const prompt = call.messages.find(message => message.role === 'user')!.content
  const marker = '【确定性引擎记录的真实推演轨迹】：'
  expect(prompt).toContain(marker)
  const json = prompt.split(marker)[1].split('\n\n请严格依据')[0].trim()
  return JSON.parse(json) as Trace
}
