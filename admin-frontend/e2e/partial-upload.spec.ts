import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test } from '@playwright/test'

test('lost extra-video response survives reload without duplicating content or video', async ({ page }) => {
  await page.goto('/admin/login')
  await page.locator('#email').fill('admin@vertexar.com')
  await page.locator('#password').fill('admin123')
  await page.locator('form button[type="submit"], form input[type="submit"]').first().click()
  await expect(page).toHaveURL(/\/admin-v2|\/admin\/?$/)
  const company = (await (await page.request.get('/api/admin-v2/options/companies')).json()).items[0]
  const project = (await (await page.request.get(`/api/admin-v2/options/projects?company_id=${company.id}`)).json()).items[0]
  await page.goto('/admin-v2/content/new')
  await page.locator('.form-group:has(> span:text-is("Компания *")) select').selectOption(String(company.id))
  const projectSelect = page.locator('.form-group:has(> span:text-is("Проект *")) select')
  await expect(projectSelect.locator(`option[value="${project.id}"]`)).toHaveCount(1)
  await projectSelect.selectOption(String(project.id))
  const root = path.resolve(process.cwd(), '..', 'test_data')
  await page.locator('input[accept="image/jpeg,image/png"]').setInputFiles(path.join(root, 'valid_test_image.png'))
  const bytes = await readFile(path.join(root, 'test_video.mp4'))
  const extra = { name: 'recover-story.mp4', mimeType: 'video/mp4', buffer: bytes }
  await page.locator('input[accept="video/mp4,video/webm,video/quicktime"]').setInputFiles([
    { ...extra, name: 'first-story.mp4' }, extra,
  ])
  await expect(page.locator('.tiny-spinner')).toHaveCount(0)
  let creates = 0
  page.on('request', (request) => {
    if (request.method() === 'POST' && /\/api\/companies\/\d+\/projects\/\d+\/ar-content$/.test(request.url())) creates++
  })
  let intercepted = false
  await page.route('**/api/videos/ar-content/*/videos', async (route) => {
    if (intercepted || route.request().method() !== 'POST') return route.continue()
    intercepted = true
    const committed = await route.fetch()
    expect(committed.ok(), await committed.text()).toBeTruthy()
    await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Response lost after commit' }) })
  })
  await page.getByRole('button', { name: 'Сохранить', exact: true }).first().click()
  const success = page.locator('.creation-success')
  await expect(success).toBeVisible()
  await expect(success).toContainText('Ошибка — можно повторить')
  const contentLink = await success.getByRole('link', { name: 'Открыть карточку' }).getAttribute('href')
  const contentId = Number(contentLink?.split('/').pop())
  expect(contentId).toBeGreaterThan(0)
  await page.reload()
  await expect(success).toBeVisible()
  await success.locator('input[type="file"]').setInputFiles(extra)
  await success.getByRole('button', { name: 'Повторить оставшиеся загрузки' }).click()
  await expect(success.getByText('recover-story.mp4 — Загружено')).toBeVisible()
  expect(creates).toBe(1)
  const videos = await (await page.request.get(`/api/videos/ar-content/${contentId}/videos`)).json()
  expect(videos).toHaveLength(2)
  await page.setViewportSize({ width: 360, height: 800 })
  const closeMenu = page.getByRole('button', { name: 'Закрыть меню' })
  if (await page.locator('.sidebar.open').count()) await closeMenu.click()
  await page.screenshot({ path: '../artifacts/integration-partial-upload-mobile.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})
