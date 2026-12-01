import { expect, test, type Page } from '@playwright/test'
import type { ModelDetail } from '../../src/types/api'
import { act, confirm, generate, latest, login, providerCalls, scenario, start } from './helpers'

async function fillViewport(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height })
  await expect.poll(() => page.evaluate(() => {
    const viewport = document.documentElement.clientWidth
    const shell = document.querySelector('.app-shell')?.getBoundingClientRect()
    const layout = document.querySelector('.studio-layout')?.getBoundingClientRect()
    return !!shell && !!layout && Math.abs(shell.width - viewport) < 1 &&
      Math.abs(layout.width - viewport) < 1 && document.documentElement.scrollWidth <= viewport
  })).toBe(true)
}

test('回退到历史规则生成待确认版本，工作台在宽屏和手机填满可用宽度', async ({ page, request }, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await scenario(request, 'valid')
  await login(page)
  let model = await generate(page)
  model = await confirm(page, model)
  const original = latest(model)
  const originalTrace = await start(page)
  for (const [width, height] of [[2560, 900], [1920, 900], [1200, 850], [768, 900], [667, 375], [390, 844], [320, 720]]) {
    await fillViewport(page, width, height)
  }
  await fillViewport(page, 1920, 1000)
  await expect(page.locator('.state-graph__canvas')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('wide-workspace.png'), fullPage: true })

  const base = `/api/fsm/models/${model.id}`
  await page.getByLabel('补充或修改意见').fill('全部解决，保留这些状态和转移规则。')
  const revised = await act<ModelDetail>(page, base + '/clarifications', () =>
    page.getByRole('button', { name: '提交反馈并生成修订版本', exact: true }).click())
  expect(latest(revised).version).toBe(2)
  const before = await providerCalls(request)

  await fillViewport(page, 390, 844)
  const history = page.getByRole('button', { name: '历史版本', exact: true })
  await history.click()
  const dialog = page.getByRole('dialog', { name: '回退版本', exact: true })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: '恢复为新版本', exact: true })).toBeDisabled()
  await dialog.getByLabel('选择历史版本').selectOption(original.id)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  const unchanged = await page.request.get(base)
  expect(unchanged.ok()).toBe(true)
  expect(latest(await unchanged.json() as ModelDetail).id).toBe(revised.latest_version_id)
  await history.click()
  await dialog.getByLabel('选择历史版本').selectOption(original.id)
  await dialog.getByText('查看状态与转移规则', { exact: true }).click()
  await expect(dialog.getByText(/^初始状态/)).toBeVisible()
  await expect(dialog).toContainText(original.document.scene_name)
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
  await dialog.screenshot({ path: testInfo.outputPath('history-mobile.png') })

  const restored = await act<ModelDetail>(page, base + '/restore', () =>
    dialog.getByRole('button', { name: '恢复为新版本', exact: true }).click())
  const version = latest(restored)
  expect(version.version).toBe(3)
  expect(version.status).toBe('pending')
  expect(version.document).toEqual(original.document)
  expect(restored.versions.slice(1)).toEqual(revised.versions)
  await expect(page.getByText('已恢复历史规则。请确认新版本后再推演。', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '开始推演', exact: true })).toHaveCount(0)
  expect(await providerCalls(request)).toEqual(before)
  const old = await page.request.get(`/api/traces/${originalTrace.trace_id}`)
  expect(old.status()).toBe(200)
  expect(await old.json()).toEqual(originalTrace)
  await confirm(page, restored)
  expect((await start(page)).model_version_id).toBe(version.id)
  await fillViewport(page, 320, 720)
})
