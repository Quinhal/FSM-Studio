import { expect, test, type Page, type Response } from '@playwright/test'
import { readFileSync } from 'node:fs'
import type { ModelDetail, ModelList, ModelVersion, Review, Trace } from '../src/types/api'

function deploymentPassword(): string {
  const filename = process.env.FSM_DEPLOY_ENV_FILE
  if (!filename) throw new Error('FSM_DEPLOY_ENV_FILE is required.')
  const lines = readFileSync(filename, 'utf8').replace(/^\uFEFF/, '').split(/\r?\n/)
  const matches = lines.filter(line => /^\s*SHARED_PASSWORD\s*=/.test(line))
  if (matches.length !== 1) throw new Error('Deployment environment must contain one SHARED_PASSWORD entry.')
  const raw = matches[0].slice(matches[0].indexOf('=') + 1).trim()
  const quoted = raw.match(/^'([^']*)'\s*(?:#.*)?$/)
  const value = quoted ? quoted[1] : raw
  if (!value || (!quoted && /[\s'"#$]/.test(value))) {
    throw new Error('Use a plain or single-quoted SHARED_PASSWORD in the deployment environment.')
  }
  return value
}

const password = deploymentPassword()
const errors = new WeakMap<Page, string[]>()

function responseFor(method: string, route: string) {
  return (response: Response) => response.request().method() === method && new URL(response.url()).pathname === route
}

async function ready(page: Page) {
  await expect(page.locator('.operation-status')).toHaveText('工作台已就绪')
}

async function action<T>(page: Page, route: string, perform: () => Promise<unknown>, status = 200): Promise<T> {
  const pending = page.waitForResponse(responseFor('POST', route), { timeout: 220_000 })
  await perform()
  const response = await pending
  expect(response.status(), `Unexpected status at ${route}`).toBe(status)
  const body = await response.json() as T
  await ready(page)
  return body
}

function latest(model: ModelDetail) {
  const version = model.versions.find(item => item.id === model.latest_version_id)
  expect(version).toBeDefined()
  return version!
}

async function models(page: Page): Promise<ModelList> {
  const response = await page.request.get('/api/fsm/models?limit=100')
  expect(response.status()).toBe(200)
  return response.json() as Promise<ModelList>
}

async function selectCase(page: Page, seed: string, name: string) {
  const listing = await models(page)
  const item = listing.items.find(model => model.seed_key === seed)
  expect(item, `Missing classic example ${seed}`).toBeDefined()
  await page.getByRole('button', { name: new RegExp(`经典案例.*${name}`) }).click()
  await ready(page)
  const response = await page.request.get(`/api/fsm/models/${item!.id}?version_limit=100`)
  expect(response.status()).toBe(200)
  const model = await response.json() as ModelDetail
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  return model
}

async function ensureConfirmed(page: Page, model: ModelDetail) {
  if (latest(model).status === 'confirmed') return latest(model)
  await expect(page.getByRole('heading', { name: '先确认，再推演', exact: true })).toBeVisible()
  await page.getByLabel('我已核对状态与转移规则').check()
  if (latest(model).document.ambiguities.length) {
    await page.getByLabel('明确接受当前全部剩余默认假设').check()
  }
  const result = await action<ModelDetail>(page, `/api/fsm/models/${model.id}/confirm`, () =>
    page.getByRole('button', { name: '确认此版本，允许推演', exact: true }).click())
  expect(latest(result).status).toBe('confirmed')
  return latest(result)
}

async function start(page: Page): Promise<Trace> {
  const button = page.getByRole('button', { name: '开始推演', exact: true })
  return action<Trace>(page, '/api/simulations', () => button.click(), 201)
}

async function checkTrace(page: Page, trace: Trace, version: ModelVersion) {
  const response = await page.request.get(`/api/traces/${trace.trace_id}`)
  expect(response.status()).toBe(200)
  expect(await response.json()).toEqual(trace)
  const labels = new Map(version.document.states.map(item => [item.id, item.label]))
  const events = new Map(version.document.events.map(item => [item.id, item.label]))
  await expect(page.locator('.current-state code')).toHaveText(trace.current_state)
  await expect(page.locator('.fsm-node--active')).toHaveCount(1)
  await expect(page.locator('.fsm-node--active strong')).toHaveText(labels.get(trace.current_state)!)
  const rows = page.locator('.trace-list > li')
  await expect(rows).toHaveCount(trace.trace_logs.length)
  for (const [index, log] of trace.trace_logs.entries()) {
    await expect(rows.nth(index).locator('.trace-route')).toHaveText(`${labels.get(log.source)} → ${labels.get(log.target)}`)
    await expect(rows.nth(index).locator('small')).toHaveText(events.get(log.event) ?? log.event)
    await expect(rows.nth(index).locator('.trace-outcome')).toHaveText(log.status === 'ACCEPTED' ? '通过' : '拦截')
  }
}

async function checkInactiveNodes(page: Page) {
  const nodes = page.locator('.fsm-node:not(.fsm-node--active)')
  for (const node of await nodes.all()) {
    await expect(node).toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await expect(node).toHaveCSS('border-left', '1px solid rgb(119, 132, 154)')
  }
}

async function checkLightTheme(page: Page, acceptedEdge = false) {
  // Assert served, browser-computed colors so stale dark assets cannot pass health checks alone.
  await expect(page.locator('html')).toHaveCSS('color-scheme', 'light')
  await expect(page.locator('html')).toHaveCSS('background-color', 'rgb(245, 247, 251)')
  await expect(page.getByRole('button', { name: '＋ 新建模型', exact: true })).toHaveCSS('background-color', 'rgb(67, 56, 202)')
  await expect(page.locator('.fsm-node--active')).toHaveCSS('background-color', 'rgb(232, 246, 240)')
  await expect(page.locator('.fsm-node--active')).toHaveCSS('border-top-color', 'rgb(8, 117, 101)')
  await expect(page.locator('.current-state strong')).toHaveCSS('color', 'rgb(8, 117, 101)')
  await checkInactiveNodes(page)
  if (acceptedEdge) {
    const edge = page.locator('.react-flow__edge-path[style*="--graph-edge-active"]')
    await expect(edge).toHaveCount(1)
    await expect(edge).toHaveCSS('stroke', 'rgb(8, 117, 101)')
    const arrow = page.locator('marker polyline[style*="--graph-edge-active"]')
    await expect(arrow).toHaveCount(1)
    await expect(arrow).toHaveCSS('fill', 'rgb(8, 117, 101)')
    await expect(arrow).toHaveCSS('stroke', 'rgb(8, 117, 101)')
  }
}

test.beforeEach(async ({ page, browser }, testInfo) => {
  testInfo.annotations.push({ type: 'browser', description: `${browser.browserType().name()} ${browser.version()}` })
  const accessMode = process.env.FSM_DEPLOY_ACCESS_MODE ?? 'public'
  testInfo.annotations.push({ type: 'access_mode', description: accessMode })
  testInfo.annotations.push({
    type: 'environment',
    description: accessMode === 'ssh-tunnel'
      ? 'SSH隧道访问服务器真实Nginx + FastAPI + SQLite，无应用API替换；不证明公网端口可达'
      : '公网访问服务器真实Nginx + FastAPI + SQLite，无应用API替换',
  })
  const seen: string[] = []
  errors.set(page, seen)
  page.on('pageerror', error => seen.push(error.message))
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/')
  try {
    await page.getByLabel('共享口令').fill(password)
  } catch {
    // Replace Playwright's action log so it cannot include the fill argument.
    throw new Error('The deployment login form could not be filled.')
  }
  const pending = page.waitForResponse(responseFor('POST', '/api/auth/login'))
  await page.getByRole('button', { name: '进入工作台', exact: true }).click()
  expect((await pending).status()).toBe(200)
  await ready(page)
})

test.afterEach(async ({ page }) => {
  expect(errors.get(page), 'Uncaught browser errors').toEqual([])
})

test('部署三案例、图与真实轨迹、非法事件 Undo、刷新及移动端通过', async ({ page, context }, testInfo) => {
  const cookie = (await context.cookies()).find(item => item.name === 'fsm_session')
  expect(cookie ? { httpOnly: cookie.httpOnly, sameSite: cookie.sameSite, path: cookie.path, secure: cookie.secure } : undefined)
    .toEqual({ httpOnly: true, sameSite: 'Lax', path: '/api', secure: new URL(page.url()).protocol === 'https:' })
  const cases = [
    { seed: 'login_lock', name: '登录锁定', event: '密码错误', state: 'fail_1' },
    { seed: 'smart_door', name: '智能门禁', event: '有效刷卡', state: 'unlocked' },
    { seed: 'traffic_light', name: '交通信号灯', event: '计时结束', state: 'green' },
  ]
  let trace: Trace | undefined
  let version: ModelVersion | undefined
  for (const item of cases) {
    const model = await selectCase(page, item.seed, item.name)
    version = await ensureConfirmed(page, model)
    await expect(page.locator('.fsm-node')).toHaveCount(version.document.states.length)
    await expect(page.locator('.fsm-node--active')).toHaveCount(0)
    await checkInactiveNodes(page)
    if (item.seed === 'login_lock') {
      await page.locator('.state-graph__canvas').screenshot({ path: testInfo.outputPath('deployment-neutral-nodes.png') })
    }
    trace = await start(page)
    await checkTrace(page, trace, version)
    await checkLightTheme(page)
    trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
      page.getByRole('button', { name: new RegExp(`^${item.event} `) }).click())
    expect(trace.current_state).toBe(item.state)
    await checkTrace(page, trace, version)
    await checkLightTheme(page, true)
  }
  const active = trace!
  await page.getByText('测试其他事件', { exact: true }).click()
  await page.getByLabel('事件 ID', { exact: true }).fill('deployment_unknown_event')
  trace = await action<Trace>(page, `/api/simulations/${active.trace_id}/steps`, () =>
    page.getByRole('button', { name: '尝试事件', exact: true }).click())
  expect(trace.trace_logs.at(-1)).toMatchObject({ status: 'REJECTED', source: 'green', target: 'green' })
  await checkTrace(page, trace, version!)
  trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/undo`, () =>
    page.getByRole('button', { name: '撤销上一步（Undo）', exact: true }).click())
  expect(trace.trace_logs).toHaveLength(1)
  await checkTrace(page, trace, version!)
  await page.reload()
  await ready(page)
  await checkTrace(page, trace, version!)
  await checkLightTheme(page, true)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath('deployment-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.getByRole('button', { name: '适应画布', exact: true }).click()
  await checkLightTheme(page, true)
  await page.locator('.state-graph__canvas').screenshot({ path: testInfo.outputPath('deployment-mobile-graph.png') })
  const beforeZoom = (await page.locator('.fsm-node--active').boundingBox())!.width
  await page.getByRole('button', { name: '放大状态图', exact: true }).click()
  await expect.poll(async () => (await page.locator('.fsm-node--active').boundingBox())!.width).toBeGreaterThan(beforeZoom)
  await page.locator('.state-graph__canvas').screenshot({ path: testInfo.outputPath('deployment-mobile-zoomed.png') })
  trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/undo`, () =>
    page.getByRole('button', { name: '撤销上一步（Undo）', exact: true }).click())
  expect(trace.current_state).toBe(version!.document.initial_state)
  await checkTrace(page, trace, version!)
  await checkLightTheme(page)
  await expect(page.locator('.react-flow__edge-path[style*="--graph-edge-active"]')).toHaveCount(0)
})

test('部署自建案例删除、关联轨迹清理与经典案例保护', async ({ page }, testInfo) => {
  test.skip(process.env.FSM_DEPLOY_LIVE_LLM !== 'true', 'Creating a disposable model requires explicitly enabled real provider calls.')
  test.setTimeout(300_000)
  await selectCase(page, 'login_lock', '登录锁定')
  await expect(page.getByRole('button', { name: '删除案例', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '＋ 新建模型', exact: true }).click()
  await page.getByLabel('场景规则').fill('案例名「删除功能验收」。初始状态关闭，点击按钮时从关闭切到打开，再点击从打开切回关闭。只有这两个状态和这一个事件。')
  const pending = page.waitForResponse(responseFor('POST', '/api/fsm/models'), { timeout: 220_000 })
  await page.getByRole('button', { name: '生成状态机 →', exact: true }).click()
  const created = await pending
  expect(created.status()).toBe(201)
  const model = await created.json() as ModelDetail
  const path = `/api/fsm/models/${model.id}`
  expect(model.seed_key).toBeNull()
  try {
    await testInfo.attach('disposable-model', {
      body: JSON.stringify({ model_id: model.id, version_id: model.latest_version_id }),
      contentType: 'application/json',
    })
    await ready(page)
    const version = await ensureConfirmed(page, model)
    const trace = await start(page)
    await checkTrace(page, trace, version)
    await testInfo.attach('disposable-trace', {
      body: JSON.stringify({ trace_id: trace.trace_id }),
      contentType: 'application/json',
    })
    await page.setViewportSize({ width: 390, height: 844 })
    const button = page.getByRole('button', { name: '删除案例', exact: true })
    const dialog = page.getByRole('dialog', { name: /^删除案例「/ })
    await button.click()
    await expect(dialog).toContainText('历史版本和推演轨迹')
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await dialog.getByRole('button', { name: '取消', exact: true }).click()
    expect((await page.request.get(path)).status()).toBe(200)
    await button.click()
    const response = page.waitForResponse(responseFor('DELETE', path))
    await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
    expect((await response).status()).toBe(200)
    await expect(page.getByText('案例已删除。', { exact: true })).toBeVisible()
    expect((await page.request.get(path)).status()).toBe(404)
    expect((await page.request.get(`/api/traces/${trace.trace_id}`)).status()).toBe(404)
    await page.reload()
    await ready(page)
    expect((await models(page)).items.some(item => item.id === model.id)).toBe(false)
    await selectCase(page, 'login_lock', '登录锁定')
    await expect(button).toHaveCount(0)
  } finally {
    // Clean up only this run's model, conditional on the version it created.
    const remaining = await page.request.get(path)
    if (remaining.ok()) {
      const current = await remaining.json() as ModelDetail
      expect([current.id, current.seed_key, current.latest_version_id]).toEqual([model.id, null, model.latest_version_id])
      expect((await page.request.delete(path, { data: { model_version_id: model.latest_version_id } })).status()).toBe(200)
    } else {
      expect(remaining.status()).toBe(404)
    }
  }
})

test('未配置真实 LLM 时建模与复盘明确返回 503，不伪造成功', async ({ page }, testInfo) => {
  test.skip(process.env.FSM_DEPLOY_EXPECT_NO_LLM !== 'true', 'Only run this negative check when deployment explicitly has no LLM configuration.')
  testInfo.annotations.push({ type: 'limitation', description: '只验证未配置服务时的明确错误；真实LLM内容质量未验收' })
  const listing = await models(page)
  await page.getByRole('button', { name: '＋ 新建模型', exact: true }).click()
  await page.getByLabel('场景规则').fill('密码连续输错三次后锁定，之前输对可以登录。')
  const rejected = await action<{ error: { code: string } }>(page, '/api/fsm/models', () =>
    page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 503)
  expect(rejected.error.code).toBe('llm_not_configured')
  await expect(page.getByRole('alert')).toContainText('尚未配置大模型服务')
  expect((await models(page)).total).toBe(listing.total)
  const model = await selectCase(page, 'traffic_light', '交通信号灯')
  await ensureConfirmed(page, model)
  const trace = await start(page)
  const review = await action<{ error: { code: string } }>(page, `/api/traces/${trace.trace_id}/review`, () =>
    page.getByRole('button', { name: '生成复盘', exact: true }).click(), 503)
  expect(review.error.code).toBe('llm_not_configured')
  await expect(page.getByRole('alert')).toContainText('尚未配置大模型服务')
  await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toHaveCount(0)
  await page.screenshot({ path: testInfo.outputPath('llm-unconfigured.png'), fullPage: true })
})

test('真实三 Agent：生成、修订、确认、分支推演与轨迹复盘', async ({ page }, testInfo) => {
  test.skip(process.env.FSM_DEPLOY_LIVE_LLM !== 'true', 'Requires explicitly enabled real provider calls.')
  test.setTimeout(600_000)
  testInfo.annotations.push({ type: 'llm', description: '服务器真实外部 LLM 调用，无模型响应替换' })
  await page.getByRole('button', { name: '＋ 新建模型', exact: true }).click()
  await page.getByLabel('输入方式').selectOption('code')
  await page.getByLabel('场景规则').fill(
    '交通灯伪代码（恰好三个状态、一个事件）：\nstate = red\non timer_tick:\n  if state == red: state = green\n  elif state == green: state = yellow\n  else: state = red\n没有其他事件、条件或终态。',
  )
  const generated = await action<ModelDetail>(page, '/api/fsm/models', () =>
    page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 201)
  const initial = latest(generated)
  expect(initial.status).toBe('pending')
  expect(initial.document.states).toHaveLength(3)
  await expect(page.locator('.react-flow__node')).toHaveCount(3)
  await page.getByLabel('补充或修改意见').fill(
    '确认启动红灯，按红绿黄循环；已回答全部边界假设，请清除已回答歧义。保持所有已有状态和事件ID及转移不变，不添加新规则。',
  )
  const revised = await action<ModelDetail>(page, `/api/fsm/models/${generated.id}/clarifications`, () =>
    page.getByRole('button', { name: '提交反馈并生成修订版本', exact: true }).click())
  const candidate = latest(revised)
  expect(candidate.version).toBe(initial.version + 1)
  expect(candidate.document.states.map(item => item.id).sort()).toEqual(initial.document.states.map(item => item.id).sort())
  expect(candidate.document.events.map(item => item.id).sort()).toEqual(initial.document.events.map(item => item.id).sort())
  const rules = (v: ModelVersion) => v.document.transitions.map(t => [t.source, t.event, t.target].join('|')).sort()
  expect(rules(candidate)).toEqual(rules(initial))
  const version = await ensureConfirmed(page, revised)
  let trace = await start(page)
  const advance = async () => {
    const edge = version.document.transitions.find(item => item.source === trace.current_state)!
    const label = version.document.events.find(item => item.id === edge.event)!.label
    trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
      page.getByRole('button', { name: `${label} 单步前进 →`, exact: true }).click())
    expect(trace.current_state).toBe(edge.target)
    await checkTrace(page, trace, version)
  }
  await advance()
  await page.getByText('测试其他事件', { exact: true }).click()
  await page.getByLabel('事件 ID', { exact: true }).fill('live_unknown_event')
  trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
    page.getByRole('button', { name: '尝试事件', exact: true }).click())
  expect(trace.trace_logs.at(-1)?.status).toBe('REJECTED')
  trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/undo`, () =>
    page.getByRole('button', { name: '撤销上一步（Undo）', exact: true }).click())
  await advance()
  trace = await action<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
    page.getByRole('button', { name: '尝试事件', exact: true }).click())
  await checkTrace(page, trace, version)
  const review = await action<Review>(page, `/api/traces/${trace.trace_id}/review`, async () => {
    await page.getByRole('button', { name: '生成复盘', exact: true }).click()
    await expect(page.getByRole('button', { name: '正在复盘…', exact: true })).toBeDisabled()
  })
  expect(review).toMatchObject({ trace_id: trace.trace_id, model_version_id: version.id, trace_version: trace.version })
  expect(review.text.trim()).not.toBe('')
  await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toBeVisible()
  await checkLightTheme(page)
  await testInfo.attach('live-agent-result', {
    body: JSON.stringify({ model_id: generated.id, version_id: version.id, trace, review }, null, 2),
    contentType: 'application/json',
  })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath('live-three-agents.png'), fullPage: true })
  await page.reload()
  await ready(page)
  await checkTrace(page, trace, version)
  await checkLightTheme(page)
})
