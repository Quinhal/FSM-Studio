import { expect, test } from '@playwright/test'
import { assertTrace, confirm, generate, latest, ready, scenario, secureURL, start, step, undo } from './helpers'

test.use({ ignoreHTTPSErrors: true })

for (const transport of ['HTTP', 'HTTPS'] as const) {
  test.describe(transport, () => {
    if (transport === 'HTTPS') test.use({ baseURL: secureURL })
    test(`${transport} 快捷链接免输口令进入实验，推演、Undo、刷新和退出生效`, async ({ page, context }, testInfo) => {
      const base = transport === 'HTTPS' ? secureURL : testInfo.project.use.baseURL!
      const errors: string[] = []
      page.on('pageerror', error => errors.push(error.message))
      await page.goto(`${base}/`)
      await expect(page.getByLabel('共享口令')).toBeVisible()
      expect((await page.request.get(`${base}/api/auth/me`)).status()).toBe(401)

      await page.goto(`${base}/fsm2026?next=https://untrusted.example`)
      await expect(page).toHaveURL(`${base}/`)
      await expect(page.getByRole('button', { name: '退出登录', exact: true })).toBeVisible()
      await expect(page.getByLabel('共享口令')).toHaveCount(0)
      await ready(page)
      expect((await page.request.get(`${base}/api/auth/me`)).status()).toBe(200)
      const cookie = (await context.cookies()).find(item => item.name === 'fsm_session')!
      expect(cookie.httpOnly).toBe(true)
      expect(cookie.path).toBe('/api')
      expect(cookie.sameSite).toBe('Lax')
      expect(cookie.secure).toBe(transport === 'HTTPS')

      await scenario(page.request, 'valid')
      const model = await confirm(page, await generate(page))
      expect(latest(model).status).toBe('confirmed')
      const document = latest(model).document
      const firstTransition = document.transitions.find(item => item.source === document.initial_state)!
      const eventLabel = document.events.find(item => item.id === firstTransition.event)!.label
      const targetLabel = document.states.find(item => item.id === firstTransition.target)!.label
      const initialLabel = document.states.find(item => item.id === document.initial_state)!.label
      let trace = await start(page)
      trace = await step(page, trace, eventLabel)
      await assertTrace(page, trace, targetLabel)
      trace = await undo(page, trace)
      await assertTrace(page, trace, initialLabel)
      await page.reload()
      await ready(page)
      await assertTrace(page, trace, initialLabel)
      await page.screenshot({ path: testInfo.outputPath(`demo-entry-${transport.toLowerCase()}.png`), fullPage: true })

      await page.getByRole('button', { name: '退出登录', exact: true }).click()
      await expect(page.getByLabel('共享口令')).toBeVisible()
      expect((await page.request.get(`${base}/api/auth/me`)).status()).toBe(401)
      await page.goto(`${base}/fsm2026`)
      await ready(page)
      await expect(page.getByRole('button', { name: '退出登录', exact: true })).toBeVisible()
      expect(errors).toEqual([])
    })
  })
}
