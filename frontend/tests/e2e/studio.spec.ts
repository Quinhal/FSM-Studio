import { expect, request as playwrightRequest, test, type Page } from '@playwright/test'
import type { ModelDetail, Review, Trace } from '../../src/types/api'
import {
  act, assertTrace, compose, confirm, dummyProviderKey, generate, latest, listModels,
  login, matches, password, providerCalls, providerURL, ready, reviewSnapshot, scenario, secureURL,
  start, step, undo,
} from './helpers'

const pageErrors = new WeakMap<Page, string[]>()

test.beforeEach(async ({ request, page, browser }) => {
  await scenario(request, 'valid')
  const errors: string[] = []
  pageErrors.set(page, errors)
  page.on('pageerror', error => errors.push(error.message))
  // An application exception must fail acceptance even when subsequent UI actions succeed.
  test.info().annotations.push({ type: 'environment', description: '真实浏览器 + 同源代理 + FastAPI + SQLite + 本地兼容模型服务' })
  test.info().annotations.push({ type: 'browser', description: `${browser.browserType().name()} ${browser.version()}` })
})

test.afterEach(async ({ page }) => {
  expect(pageErrors.get(page), '浏览器未捕获异常').toEqual([])
})

test.describe('HTTP 同源完整工作流', () => {
  test.beforeEach(async ({ page }) => { await login(page) })

  test('HTTP 会话可用，三个经典案例可确认、推演，移动端可操作', async ({ page, context, request }, testInfo) => {
    const cookie = (await context.cookies()).find(item => item.name === 'fsm_session')!
    expect(cookie).toMatchObject({ httpOnly: true, secure: false, sameSite: 'Lax', path: '/api' })
    expect((await page.request.get('/api/auth/me')).status()).toBe(200)
    const listing = await listModels(page)
    const cases = [
      { key: 'login_lock', name: '登录锁定', event: '密码错误', state: 'fail_1', label: '失败一次' },
      { key: 'smart_door', name: '智能门禁', event: '有效刷卡', state: 'unlocked', label: '已解锁' },
      { key: 'traffic_light', name: '交通信号灯', event: '计时结束', state: 'green', label: '绿灯' },
    ]
    for (const item of cases) {
      expect(listing.items.filter(model => model.seed_key === item.key)).toHaveLength(1)
      await page.getByRole('button', { name: new RegExp(`经典案例.*${item.name}`) }).click()
      await ready(page)
      const model = await (await page.request.get(`/api/fsm/models/${listing.items.find(model => model.seed_key === item.key)!.id}`)).json() as ModelDetail
      await expect(page.getByRole('heading', { name: item.name, exact: true })).toBeVisible()
      await expect(page.getByRole('heading', { name: '交互推演', exact: true })).toBeVisible()
      if (latest(model).status !== 'confirmed') await confirm(page, model)
      let trace = await start(page)
      trace = await step(page, trace, item.event)
      expect(trace.current_state).toBe(item.state)
      await assertTrace(page, trace, item.label)
    }
    expect(await providerCalls(request)).toHaveLength(0)
    await page.screenshot({ path: testInfo.outputPath('desktop-case.png'), fullPage: true })
    await page.setViewportSize({ width: 390, height: 844 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.getByRole('button', { name: '撤销上一步（Undo）', exact: true }).click()
    await ready(page)
    await expect(page.locator('.current-state code')).toHaveText('red')
    await page.getByRole('button', { name: '适应画布', exact: true }).click()
    await page.locator('.state-graph__canvas').screenshot({ path: testInfo.outputPath('mobile-graph.png') })
  })

  test('自建案例确认删除后移除关联轨迹并清除恢复状态，经典案例保留', async ({ page }) => {
    const baseline = await listModels(page)
    const classic = page.getByRole('button', { name: /经典案例.*登录锁定/ })
    await classic.click()
    await ready(page)
    await expect(page.getByRole('button', { name: '删除案例', exact: true })).toHaveCount(0)
    const model = await generate(page)
    await confirm(page, model)
    const trace = await step(page, await start(page), '密码错误')
    const path = `/api/fsm/models/${model.id}`
    const button = page.getByRole('button', { name: '删除案例', exact: true })
    await button.click()
    const dialog = page.getByRole('dialog', { name: /^删除案例「/ })
    await expect(dialog).toBeVisible()
    await expect(dialog).toContainText('历史版本和推演轨迹')
    await expect(dialog.getByRole('button', { name: '取消', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    expect((await page.request.get(path)).status()).toBe(200)
    await button.click()
    await dialog.getByRole('button', { name: '取消', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect((await page.request.get(path)).status()).toBe(200)
    await button.click()
    const response = page.waitForResponse(matches('DELETE', path))
    await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
    expect((await response).status()).toBe(200)
    await expect(page.getByText('案例已删除。', { exact: true })).toBeVisible()
    await expect.poll(() => page.evaluate(() => localStorage.getItem('fsm-studio-selection'))).toBeNull()
    expect((await page.request.get(path)).status()).toBe(404)
    expect((await page.request.get(`/api/traces/${trace.trace_id}`)).status()).toBe(404)
    await page.reload()
    await ready(page)
    expect(await listModels(page)).toEqual(baseline)
    await classic.click()
    await ready(page)
    await expect(button).toHaveCount(0)
  })

  test('自然语言、部分及全部澄清、确认、Undo 分支与真实轨迹 JSON 复盘贯通', async ({ page, request }, testInfo) => {
    const browserRequests: { url: string; body: string; authorization?: string }[] = []
    page.on('request', item => browserRequests.push({ url: item.url(), body: item.postData() ?? '', authorization: item.headers().authorization }))
    const input = '密码输错三次后锁定；锁定前输对密码则登录成功。'
    let model = await generate(page, input)
    const initialVersion = latest(model)
    expect(initialVersion.document.ambiguities).toHaveLength(2)
    expect(initialVersion.status).toBe('pending')
    await expect(page.getByRole('button', { name: '确认此版本，允许推演', exact: true })).toBeDisabled()
    const denied = await page.request.post('/api/simulations', { data: { model_version_id: initialVersion.id } })
    expect(denied.status()).toBe(409)
    expect((await denied.json()).error.code).toBe('model_unconfirmed')
    await page.getByLabel('澄清选择', { exact: true }).first().selectOption({ index: 1 })
    model = await act<ModelDetail>(page, `/api/fsm/models/${model.id}/clarifications`, () =>
      page.getByRole('button', { name: '提交反馈并生成修订版本', exact: true }).click())
    expect(latest(model).document.ambiguities).toHaveLength(1)
    expect(latest(model).status).toBe('pending')
    await page.getByLabel('我已核对状态与转移规则').check()
    await expect(page.getByRole('button', { name: '确认此版本，允许推演', exact: true })).toBeDisabled()
    await page.getByLabel('补充或修改意见').fill('全部解决，保留当前已核对的规则。')
    model = await act<ModelDetail>(page, `/api/fsm/models/${model.id}/clarifications`, () =>
      page.getByRole('button', { name: '提交反馈并生成修订版本', exact: true }).click())
    expect(latest(model).version).toBe(3)
    expect(latest(model).document.ambiguities).toHaveLength(0)
    expect(latest(model).document.states.map(state => state.id)).toEqual(initialVersion.document.states.map(state => state.id))
    await expect(page.getByRole('button', { name: '确认此版本，允许推演', exact: true })).toBeDisabled()
    model = await confirm(page, model)
    let trace = await start(page)
    expect(trace).toMatchObject({ model_version_id: model.latest_version_id, version: 0, current_state: 'idle', trace_logs: [] })
    await expect(page.getByRole('button', { name: '撤销上一步（Undo）', exact: true })).toBeDisabled()
    trace = await step(page, trace, '密码错误')
    trace = await step(page, trace, '密码错误')
    const abandonedNode = trace.trace_logs[1].node_id
    await assertTrace(page, trace, '失败两次')
    trace = await undo(page, trace)
    trace = await step(page, trace, '密码正确')
    expect(trace.trace_logs.map(log => log.event)).toEqual(['pwd_wrong', 'pwd_correct'])
    expect(trace.trace_logs.map(log => log.node_id)).not.toContain(abandonedNode)
    await page.getByText('测试其他事件', { exact: true }).click()
    await page.getByLabel('事件 ID', { exact: true }).fill('unknown_event')
    trace = await act<Trace>(page, `/api/simulations/${trace.trace_id}/steps`, () =>
      page.getByRole('button', { name: '尝试事件', exact: true }).click())
    expect(trace.trace_logs.at(-1)).toMatchObject({ status: 'REJECTED', source: 'logged_in', target: 'logged_in', event: 'unknown_event' })
    await assertTrace(page, trace, '已登录')
    expect((await providerCalls(request)).filter(call => !call.response_format)).toHaveLength(0)
    const reviewResponse = page.waitForResponse(matches('POST', `/api/traces/${trace.trace_id}/review`))
    await page.getByRole('button', { name: '生成复盘', exact: true }).click()
    const response = await reviewResponse
    expect(response.status()).toBe(200)
    expect(response.headers()['content-type']).toContain('application/json')
    const review = await response.json() as Review
    expect(review).toMatchObject({ trace_id: trace.trace_id, trace_version: trace.version, model_version_id: trace.model_version_id })
    await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toContainText('状态保持logged_in')
    const calls = await providerCalls(request)
    expect(calls[0].messages[1].content).toContain(input)
    expect(calls[0].messages[1].content).toContain('natural_language')
    expect(calls.filter(call => !call.response_format)).toHaveLength(1)
    const reviewCall = calls.at(-1)!
    expect(reviewCall).toMatchObject({ temperature: 0.4, max_tokens: 800, stream: false })
    expect(reviewSnapshot(reviewCall)).toEqual(trace)
    await page.screenshot({ path: testInfo.outputPath('branch-review.png'), fullPage: true })
    trace = await undo(page, trace)
    expect(trace.trace_logs).toHaveLength(2)
    await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toHaveCount(0)
    await assertTrace(page, trace, '已登录')
    await page.reload()
    await ready(page)
    await assertTrace(page, trace, '已登录')
    // The browser sees only the application origin; the provider key stays on the API side.
    expect(browserRequests.every(item => new URL(item.url).origin === new URL(page.url()).origin)).toBe(true)
    expect(browserRequests.every(item => item.authorization === undefined && !item.body.includes(dummyProviderKey))).toBe(true)
    const storage = await page.evaluate(() => ({ local: { ...localStorage }, session: { ...sessionStorage }, cookie: document.cookie }))
    expect(JSON.stringify(storage)).not.toContain(dummyProviderKey)
    expect(storage.cookie).not.toContain('fsm_session')
    for (const resource of await page.evaluate(() => performance.getEntriesByType('resource').map(item => item.name).filter(name => new URL(name).pathname.endsWith('.js')))) {
      const asset = await page.request.get(resource)
      expect(await asset.text()).not.toContain(dummyProviderKey)
      expect(await asset.text()).not.toContain('LLM_API_KEY')
    }
  })

  test('伪代码保留为文本，静态错误仅自愈一次并使用修复参数', async ({ page, request }) => {
    await scenario(request, 'repair_once')
    const code = 'if state == "idle" and event == "pwd_wrong":\n    state = "fail_1"\n# 此输入仅供静态建模分析'
    const model = await generate(page, code, 'code')
    expect(latest(model).status).toBe('pending')
    const calls = await providerCalls(request)
    expect(calls).toHaveLength(2)
    expect(calls[0]).toMatchObject({ temperature: 0.1, max_tokens: 2500, stream: false, response_format: { type: 'json_object' } })
    expect(calls[0].messages[1].content).toContain(code)
    expect(calls[0].messages[1].content).toContain('【输入类型】：code')
    expect(calls[1]).toMatchObject({ temperature: 0, max_tokens: 2500, stream: false })
    expect(calls[1].messages.at(-1)!.content).toContain('unknown_state')
    expect(calls[1].messages.at(-2)!.content).toContain('missing_state')
    expect(latest(model).document.transitions.some(edge => edge.target === 'missing_state')).toBe(false)
    await expect(page.getByRole('alert')).toHaveCount(0)
  })

  test('二次无效输出及无效输入均不落库，显式重新提交可恢复', async ({ page, request }) => {
    const before = (await listModels(page)).total
    await scenario(request, 'invalid_twice')
    await compose(page, '密码错误三次锁定。')
    const invalid = await act<{ error: { code: string } }>(page, '/api/fsm/models', () =>
      page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 502)
    expect(invalid.error.code).toBe('invalid_model')
    await expect(page.getByRole('alert')).toContainText('一次修复后仍未通过校验')
    expect(await providerCalls(request)).toHaveLength(2)
    expect((await listModels(page)).total).toBe(before)
    await scenario(request, 'reject_input')
    await page.getByLabel('场景规则').fill('今天天气不错。')
    const rejected = await act<{ error: { code: string } }>(page, '/api/fsm/models', () =>
      page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 422)
    expect(rejected.error.code).toBe('input_rejected')
    await expect(page.getByRole('alert')).toContainText('输入未包含可辨认的状态与事件规则')
    expect(await providerCalls(request)).toHaveLength(1)
    expect((await listModels(page)).total).toBe(before)
    await scenario(request, 'valid')
    await page.getByLabel('场景规则').fill('密码连续输错三次锁定。')
    await act<ModelDetail>(page, '/api/fsm/models', () =>
      page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 201)
    expect((await listModels(page)).total).toBe(before + 1)
    await expect(page.getByRole('alert')).toHaveCount(0)
  })

  test('真实上游超时显示加载与错误，释放操作锁后可显式重试', async ({ page, request }) => {
    const before = (await listModels(page)).total
    await scenario(request, 'timeout')
    await compose(page, '密码错误三次锁定。')
    const response = page.waitForResponse(matches('POST', '/api/fsm/models'))
    await page.getByRole('button', { name: '生成状态机 →', exact: true }).click()
    await expect(page.getByRole('button', { name: '正在生成…', exact: true })).toBeDisabled()
    await expect(page.getByLabel('场景规则')).toBeDisabled()
    expect((await response).status()).toBe(504)
    await ready(page)
    await expect(page.getByRole('alert')).toContainText('超时')
    await expect(page.getByRole('button', { name: '生成状态机 →', exact: true })).toBeEnabled()
    expect((await listModels(page)).total).toBe(before)
    expect(await providerCalls(request)).toHaveLength(1)
    await scenario(request, 'valid')
    await act<ModelDetail>(page, '/api/fsm/models', () =>
      page.getByRole('button', { name: '生成状态机 →', exact: true }).click(), 201)
    expect((await listModels(page)).total).toBe(before + 1)
  })

  test('不可达但有入边的孤立环只提示 Warning，仍可确认推演', async ({ page, request }) => {
    await scenario(request, 'warning')
    let model = await generate(page)
    expect(latest(model).warnings.length).toBeGreaterThan(0)
    await expect(page.getByRole('note')).toContainText('模型提示 · 不影响确认')
    await expect(page.locator('.fsm-node strong').filter({ hasText: /^孤立循环$/ })).toBeVisible()
    model = await confirm(page, model)
    const trace = await start(page)
    expect(trace.model_version_id).toBe(model.latest_version_id)
    await assertTrace(page, trace, '未登录')
  })

  test('另一客户端推进造成 CAS 冲突时读取真实轨迹，不重复发送事件', async ({ page }) => {
    const model = await generate(page)
    await confirm(page, model)
    const original = await start(page)
    const external = await page.request.post(`/api/simulations/${original.trace_id}/steps`, {
      data: { event_id: 'pwd_wrong', expected_version: original.version },
    })
    expect(external.status()).toBe(200)
    const authoritative = await external.json() as Trace
    const browserMutations: string[] = []
    page.on('request', item => {
      if (item.method() === 'POST' && new URL(item.url()).pathname.endsWith('/steps')) browserMutations.push(item.postData() ?? '')
    })
    await act(page, `/api/simulations/${original.trace_id}/steps`, () =>
      page.getByRole('button', { name: /^密码正确 / }).click(), 409)
    await expect(page.getByRole('alert')).toContainText('已重新读取真实轨迹')
    await assertTrace(page, authoritative, '失败一次')
    expect(browserMutations).toHaveLength(1)
    const next = await step(page, authoritative, '密码正确')
    expect(next.trace_logs.map(log => log.event)).toEqual(['pwd_wrong', 'pwd_correct'])
    expect(next.version).toBe(2)
    await assertTrace(page, next, '已登录')
  })

  test('服务端撤销会话后清空工作台并要求重登，重登恢复保存的真实轨迹', async ({ page, context }) => {
    const model = await generate(page)
    await confirm(page, model)
    let trace = await start(page)
    trace = await step(page, trace, '密码错误')
    const cookie = (await context.cookies()).find(item => item.name === 'fsm_session')!
    const external = await playwrightRequest.newContext({
      baseURL: new URL(page.url()).origin,
      extraHTTPHeaders: { Cookie: `${cookie.name}=${cookie.value}` },
    })
    try {
      const revoked = await external.post('/api/auth/logout', { data: {} })
      expect(revoked.status()).toBe(200)
    } finally { await external.dispose() }
    // The browser still owns the old Cookie; only the server-side session was revoked.
    expect((await context.cookies()).find(item => item.name === 'fsm_session')!.value).toBe(cookie.value)
    const unauthorized = page.waitForResponse(matches('GET', '/api/fsm/models'))
    await page.getByRole('button', { name: '刷新列表', exact: true }).click()
    expect((await unauthorized).status()).toBe(401)
    await expect(page.getByLabel('共享口令')).toBeVisible()
    await expect(page.getByRole('complementary', { name: '模型库' })).toHaveCount(0)
    await expect(page.locator('.current-state')).toHaveCount(0)
    await page.getByLabel('共享口令').fill(password)
    await page.getByRole('button', { name: '进入工作台', exact: true }).click()
    await ready(page)
    await assertTrace(page, trace, '失败一次')
    expect((await context.cookies()).find(item => item.name === 'fsm_session')!.value).not.toBe(cookie.value)
    await page.getByRole('button', { name: '退出登录', exact: true }).click()
    await expect(page.getByLabel('共享口令')).toBeVisible()
    expect(await page.evaluate(() => localStorage.getItem('fsm-studio-selection'))).toBeNull()
  })

  test('复盘加载期间允许前进，旧轨迹的迟到复盘被丢弃', async ({ page, request }) => {
    const model = await generate(page)
    await confirm(page, model)
    let trace = await start(page)
    await scenario(request, 'review_delayed')
    const reviewResponse = page.waitForResponse(matches('POST', `/api/traces/${trace.trace_id}/review`))
    try {
      await page.getByRole('button', { name: '生成复盘', exact: true }).click()
      await expect.poll(async () => (await providerCalls(request)).filter(call => !call.response_format).length).toBe(1)
      await expect(page.getByRole('button', { name: '正在复盘…', exact: true })).toBeDisabled()
      await expect(page.getByRole('button', { name: /^密码错误 / })).toBeEnabled()
      const stepping = page.waitForResponse(matches('POST', `/api/simulations/${trace.trace_id}/steps`))
      await page.getByRole('button', { name: /^密码错误 / }).click()
      const stepResponse = await stepping
      expect(stepResponse.status()).toBe(200)
      trace = await stepResponse.json() as Trace
    } finally {
      const released = await request.post(`${providerURL}/__e2e/release-review`, { data: {} })
      expect(released.status()).toBe(200)
    }
    const review = await (await reviewResponse).json() as Review
    expect(review.trace_version).toBe(0)
    await ready(page)
    await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toHaveCount(0)
    await assertTrace(page, trace, '失败一次')
    await scenario(request, 'valid')
    await act<Review>(page, `/api/traces/${trace.trace_id}/review`, () =>
      page.getByRole('button', { name: '生成复盘', exact: true }).click())
    await expect(page.getByRole('article', { name: '轨迹复盘内容' })).toContainText('当前状态：fail_1')
    expect(reviewSnapshot((await providerCalls(request))[0])).toEqual(trace)
  })
})

test.describe('HTTPS Cookie', () => {
  // Trust only inside this disposable test context; no OS/browser trust store is changed.
  test.use({ ignoreHTTPSErrors: true })
  test('HTTPS 配置写入 Secure HttpOnly Cookie，刷新后实际会话仍可使用', async ({ page, context }) => {
    await login(page, secureURL)
    const cookie = (await context.cookies()).find(item => item.name === 'fsm_session')!
    expect(cookie).toMatchObject({ secure: true, httpOnly: true, sameSite: 'Lax', path: '/api' })
    expect((await page.request.get(`${secureURL}/api/auth/me`)).status()).toBe(200)
    expect(await page.evaluate(() => document.cookie)).not.toContain('fsm_session')
    await page.reload()
    await ready(page)
    await expect(page.getByRole('button', { name: '退出登录', exact: true })).toBeVisible()
    expect(new URL(page.url()).protocol).toBe('https:')
  })
})
