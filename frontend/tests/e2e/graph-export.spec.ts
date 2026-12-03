import { expect, test } from '@playwright/test'
import type { ModelDetail } from '../../src/types/api'
import { readFile } from 'node:fs/promises'
import { confirm, listModels, login, ready } from './helpers'

test('导出 React Flow JSON、可编辑 SVG、PNG，并共享60秒下载冷却', async ({ page }, testInfo) => {
  await page.clock.install({ time: new Date('2040-01-01T00:00:00.000Z') })
  await login(page)
  const models = await listModels(page)
  const model = models.items.find(item => item.seed_key === 'traffic_light')!
  await page.getByRole('button', { name: /经典案例.*交通信号灯/ }).click()
  await ready(page)
  const detail = await (await page.request.get(`/api/fsm/models/${model.id}`)).json() as ModelDetail
  await confirm(page, detail)

  const jsonDownloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 React Flow JSON', exact: true }).click()
  const jsonDownload = await jsonDownloadPromise
  expect(jsonDownload.suggestedFilename()).toBe('交通信号灯.reactflow.json')
  const jsonPath = testInfo.outputPath('traffic-light.reactflow.json')
  await jsonDownload.saveAs(jsonPath)
  const payload = JSON.parse(await readFile(jsonPath, 'utf8'))
  const currentVersion = detail.versions.find(version => version.id === detail.latest_version_id)!
  expect(payload).toMatchObject({ format: 'react-flow', version: 1, sceneName: '交通信号灯' })
  expect(payload.nodes).toHaveLength(currentVersion.document.states.length)
  expect(payload.edges).toHaveLength(currentVersion.document.transitions.length)
  expect(payload.document.scene_name).toBe('交通信号灯')
  expect(payload.nodes.every((node: { position: { x: number; y: number }; data: { state: { label: string } } }) =>
    Number.isFinite(node.position.x) && Number.isFinite(node.position.y) && !!node.data.state.label)).toBe(true)

  await expect(page.getByRole('button', { name: '导出可编辑 SVG', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '导出 PNG', exact: true })).toBeDisabled()
  await expect(page.getByText(/距离下次下载还需/)).toBeVisible()
  await expect(page.getByText(/每 60 秒只能下载一个状态图文件/)).toBeVisible()

  await page.clock.fastForward(60_001)
  await expect(page.getByRole('button', { name: '导出可编辑 SVG', exact: true })).toBeEnabled()
  const svgDownloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出可编辑 SVG', exact: true }).click()
  const svgDownload = await svgDownloadPromise
  expect(svgDownload.suggestedFilename()).toBe('交通信号灯.svg')
  const svgPath = testInfo.outputPath('traffic-light.svg')
  await svgDownload.saveAs(svgPath)
  const svgText = await readFile(svgPath, 'utf8')
  expect(svgText).toContain('<svg')
  expect(svgText).toContain('交通信号灯 状态图')
  expect(svgText).toContain('计时结束')

  await page.clock.fastForward(60_001)
  const pngDownloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 PNG', exact: true }).click()
  const pngDownload = await pngDownloadPromise
  expect(pngDownload.suggestedFilename()).toBe('交通信号灯.png')
  const pngPath = testInfo.outputPath('traffic-light.png')
  await pngDownload.saveAs(pngPath)
  const png = await readFile(pngPath)
  expect(png.subarray(0, 8)).toEqual(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))
  expect(png.length).toBeGreaterThan(1000)

  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await expect(page.getByRole('button', { name: '导出 React Flow JSON', exact: true })).toBeDisabled()
})
