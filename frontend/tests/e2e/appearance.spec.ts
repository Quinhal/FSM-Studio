import { expect, test, type Locator } from '@playwright/test'
import { confirm, generate, latest, login, scenario, start, step } from './helpers'

// Check browser-computed colors, including alpha-composited ancestor surfaces.
// This covers the changed theme's text/control states; it is not a full WCAG audit.
async function contrast(target: Locator, kind: 'text' | 'border' | 'outline' = 'text') {
  const ratio = await target.evaluate((element, mode) => {
    type Color = [number, number, number, number]
    const parse = (value: string): Color => {
      const channels = value.match(/[\d.]+/g)?.map(Number)
      if (!channels || channels.length < 3) throw new Error(`Unsupported color: ${value}`)
      return [channels[0], channels[1], channels[2], channels[3] ?? 1]
    }
    const over = (top: Color, bottom: Color): Color => [
      ...top.slice(0, 3).map((channel, index) => channel * top[3] + bottom[index] * (1 - top[3])), 1,
    ] as Color
    const chain: Element[] = []
    for (let node: Element | null = element; node; node = node.parentElement) chain.unshift(node)
    let background: Color = [255, 255, 255, 1]
    for (const node of chain) {
      if (mode !== 'outline' || node !== element) {
        background = over(parse(getComputedStyle(node).backgroundColor), background)
      }
    }
    const style = getComputedStyle(element)
    const foreground = over(parse(mode === 'text' ? style.color : mode === 'border' ? style.borderTopColor : style.outlineColor), background)
    const luminance = (color: Color) => {
      const linear = color.slice(0, 3).map(value => {
        const srgb = value / 255
        return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4
      })
      return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722
    }
    const a = luminance(foreground), b = luminance(background)
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
  }, kind)
  expect(ratio, `${kind} contrast`).toBeGreaterThanOrEqual(kind === 'text' ? 4.5 : 3)
}

test('浅色配色的文字、悬停、焦点、警告、错误和移动画布可读', async ({ page, request }, testInfo) => {
  const pageErrors: string[] = []
  page.on('pageerror', error => pageErrors.push(error.message))
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await scenario(request, 'valid')
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '进入实验室' })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('light-login.png'), fullPage: true })
  for (const paragraph of await page.locator('.welcome > section > .muted').all()) {
    await contrast(paragraph)
  }
  const password = page.getByLabel('共享口令')
  await password.focus()
  await expect(password).toBeFocused()
  await contrast(password, 'outline')
  await contrast(password, 'border')
  await login(page)
  const model = await generate(page)
  const nodes = page.locator('.fsm-node')
  await expect(nodes).toHaveCount(latest(model).document.states.length)
  await expect(nodes.getByText('初始状态', { exact: true })).toHaveCount(1)
  await expect(nodes.getByText('终态', { exact: true }).first()).toBeVisible()
  await expect(page.locator('.fsm-node--active')).toHaveCount(0)
  for (const node of await nodes.all()) {
    await expect(node).toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await expect(node).toHaveCSS('border-left', '1px solid rgb(119, 132, 154)')
  }
  await contrast(page.locator('.badge.pending'))
  await contrast(page.locator('.assumption').first())
  await confirm(page, model)
  await contrast(page.locator('.confirmed-note'))
  let trace = await start(page)
  await expect(page.locator('.fsm-node--active .fsm-node__meta')).toHaveText('初始状态 · 当前')
  trace = await step(page, trace, '密码错误')
  await expect(page.locator('.fsm-node--active strong')).toHaveText('失败一次')
  await expect(page.locator('.fsm-node--active')).toHaveCount(1)
  await expect(page.locator('.fsm-node--initial')).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  await expect(page.locator('.fsm-node--initial')).toHaveCSS('border-left', '1px solid rgb(119, 132, 154)')
  await contrast(page.locator('.fsm-node--active .fsm-node__meta'))
  await contrast(page.locator('.fsm-node--active .fsm-node__description'))
  await contrast(page.locator('.current-state strong'))
  await contrast(page.locator('.current-state code'))
  await contrast(page.locator('.trace-outcome').first())
  const event = page.getByRole('button', { name: '密码错误 单步前进 →', exact: true })
  await contrast(event)
  await event.hover()
  await contrast(event)
  await contrast(event.locator('small'))
  const secondary = page.getByRole('button', { name: '适应画布', exact: true })
  await secondary.hover()
  await contrast(secondary)
  await contrast(secondary, 'border')
  const primary = page.getByRole('button', { name: '生成复盘', exact: true })
  await primary.hover()
  await contrast(primary)
  // Inline edge/marker styles must resolve in the SVG tree as well as CSS nodes.
  const active = page.locator('.react-flow__edge-path[style*="--graph-edge-active"]').first()
  await expect(active).toHaveCSS('stroke', 'rgb(8, 117, 101)')
  const arrow = page.locator('marker polyline[style*="--graph-edge-active"]')
  await expect(arrow).toHaveCount(1)
  await expect(arrow).toHaveCSS('fill', 'rgb(8, 117, 101)')
  await expect(arrow).toHaveCSS('stroke', 'rgb(8, 117, 101)')
  await page.mouse.move(0, 0)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath('light-workspace.png'), fullPage: true })
  for (const width of [375, 768]) {
    await page.setViewportSize({ width, height: 900 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await secondary.click()
    await expect(page.locator('.fsm-node--active')).toBeVisible()
    await page.locator('.state-graph__canvas').screenshot({ path: testInfo.outputPath(`light-graph-${width}.png`) })
    const beforeZoom = (await page.locator('.fsm-node--active').boundingBox())!.width
    await page.getByRole('button', { name: '放大状态图', exact: true }).click()
    await expect.poll(async () => (await page.locator('.fsm-node--active').boundingBox())!.width).toBeGreaterThan(beforeZoom)
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await scenario(request, 'warning')
  const warned = await generate(page)
  expect(latest(warned).warnings.length).toBeGreaterThan(0)
  await contrast(page.locator('.warning'))
  await scenario(request, 'timeout')
  await page.getByRole('button', { name: '＋ 新建模型', exact: true }).click()
  await page.getByLabel('场景规则').fill('密码错误三次锁定')
  await page.getByRole('button', { name: '生成状态机 →', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('超时')
  await contrast(page.getByRole('alert'))
  await contrast(page.getByRole('button', { name: '关闭提示', exact: true }))
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath('light-error.png'), fullPage: true })
  expect(pageErrors).toEqual([])
})
