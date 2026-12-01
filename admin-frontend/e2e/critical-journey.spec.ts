import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

const repoRoot = path.resolve(process.cwd(), '..')

async function csrf(page: Page): Promise<string> {
  const cookies = await page.context().cookies()
  return cookies.find((cookie) => cookie.name === 'csrf_token')?.value || ''
}

async function apiPost(page: Page, url: string, options: Parameters<APIRequestContext['post']>[1] = {}) {
  return page.request.post(url, {
    ...options,
    headers: {
      ...(options.headers || {}),
      'X-CSRF-Token': await csrf(page),
    },
  })
}

test('administrator cycle: login → create → QR → manifest → new story → old QR', async ({ page }) => {
  await page.goto('/admin/login')
  await page.locator('#email').fill('admin@vertexar.com')
  await page.locator('#password').fill('admin123')
  await page.locator('form button[type="submit"], form input[type="submit"]').first().click()
  await expect(page).toHaveURL(/\/admin-v2|\/admin\/?$/)

  await page.goto('/admin-v2')
  await expect(page.locator('main h1')).toContainText('Панель управления')
  await page.goto('/admin-v2/content')
  await expect(page.locator('main h1')).toContainText('AR-контент')

  const companies = await page.request.get('/api/admin-v2/options/companies')
  expect(companies.ok()).toBeTruthy()
  const company = (await companies.json()).items[0]
  const projectList = await page.request.get(`/api/admin-v2/options/projects?company_id=${company.id}`)
  const project = (await projectList.json()).items[0]
  expect(project, 'seeded QA project is required').toBeTruthy()

  const photoPath = path.join(repoRoot, 'test_data', 'valid_test_image.png')
  const videoPath = path.join(repoRoot, 'test_data', 'test_video.mp4')
  const firstVideo = await readFile(videoPath)

  // Real UI upload through the Vue creation form (drag/drop zones use the same
  // hidden file inputs, so setInputFiles exercises the production handlers).
  await page.getByRole('link', { name: 'Создать материал' }).first().click()
  await expect(page).toHaveURL(/\/admin-v2\/content\/new/)
  await page.locator('.form-group:has(> span:text-is("Компания *")) select.field').selectOption(String(company.id))
  const projectSelect = page.locator('.form-group:has(> span:text-is("Проект *")) select.field')
  await expect(projectSelect.locator(`option[value="${project.id}"]`)).toHaveCount(1)
  await projectSelect.selectOption(String(project.id))

  await page.locator('input[type="file"][accept="image/jpeg,image/png"]').setInputFiles(photoPath)
  await expect(page.locator('.upload-zone').first().locator('strong')).toContainText('valid_test_image.png')
  await page.locator('input[type="file"][accept="video/mp4,video/webm,video/quicktime"][multiple]').setInputFiles(videoPath)
  await expect(page.locator('.media-check strong')).toContainText('test_video.mp4')
  await expect(page.locator('.text-error')).toHaveCount(0)

  await page.locator('input[placeholder="Необязательно"]').fill('Playwright QA')
  await page.locator('input[type="number"].field').fill('1')
  await page.locator('input.switch').uncheck()
  await page.getByRole('button', { name: 'Сохранить материал' }).click()

  await expect(page.locator('.creation-success h2')).toContainText('Материал создан')
  const qrSrc = await page.locator('.creation-success img').getAttribute('src')
  expect(qrSrc).toMatch(/\/api\/ar-content\/\d+\/qr-code\.svg/)
  const contentId = Number(qrSrc!.match(/\/api\/ar-content\/(\d+)\//)![1])
  await expect(page.locator('.creation-success a.button-primary')).toHaveAttribute('download', '')

  const detail = await page.request.get(`/api/ar-content/${contentId}`)
  expect(detail.ok(), await detail.text()).toBeTruthy()
  const content = await detail.json()
  expect(content.qr_code_url).toBeTruthy()

  // Use the API's explicit UUID field. Parsing the public link was fragile and
  // produced "Invalid unique_id format" when the link had a trailing slash.
  const uniqueId = String(content.unique_id)
  expect(uniqueId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i)
  expect(content.public_url || content.unique_link).toBeTruthy()
  const publicUrl = new URL(content.public_url || content.unique_link, page.url()).href
  expect(publicUrl).toContain(uniqueId)
  const manifest = await page.request.get(`/api/viewer/ar/${uniqueId}/manifest`)
  expect(manifest.ok(), await manifest.text()).toBeTruthy()
  const firstManifest = await manifest.json()
  expect(firstManifest.manifest_version).toBe('1')
  expect(firstManifest.video.id).toBeGreaterThan(0)

  const qrSvg = await page.request.get(`/api/ar-content/${contentId}/qr-code.svg`)
  expect(qrSvg.ok()).toBeTruthy()
  expect(await qrSvg.text()).toContain('<svg')
  const qrPng = await page.request.get(content.qr_code_url)
  expect(qrPng.ok()).toBeTruthy()

  // Add a second story and schedule it via a date rule.
  const second = await apiPost(page, `/api/videos/ar-content/${content.id}/videos`, {
    multipart: {
      videos: { name: 'new-story.mp4', mimeType: 'video/mp4', buffer: firstVideo },
    },
  })
  expect(second.ok(), await second.text()).toBeTruthy()
  const videosResponse = await page.request.get(`/api/videos/ar-content/${content.id}/videos?include_schedules=true`)
  const videos = await videosResponse.json()
  expect(videos.length).toBeGreaterThanOrEqual(2)
  const newVideo = videos[videos.length - 1]

  // Additional uploads start disabled. Enable this story for scheduling while
  // retaining the original default, so only the date rule selects the new one.
  const enabled = await page.request.patch(`/api/videos/ar-content/${content.id}/videos/${newVideo.id}/active`, {
    headers: { 'X-CSRF-Token': await csrf(page) },
    data: { is_active: true },
  })
  expect(enabled.ok(), await enabled.text()).toBeTruthy()

  const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString().slice(0, 10)
  const rule = await apiPost(page, `/api/rotation/ar-content/${content.id}`, {
    data: {
      rotation_type: 'date_specific',
      default_video_id: firstManifest.video.id,
      date_rules: [{ date: tomorrow, video_id: newVideo.id, recurring: false }],
      video_sequence: [],
      is_active: true,
    },
  })
  expect(rule.ok(), await rule.text()).toBeTruthy()

  const simulation = await apiPost(page, `/api/admin-v2/ar-content/${content.id}/playback-simulate`, {
    data: { at: `${tomorrow}T12:00:00`, timezone: 'Asia/Yekaterinburg' },
  })
  expect(simulation.ok(), await simulation.text()).toBeTruthy()
  const simulated = await simulation.json()
  expect(simulated.video_id).toBe(newVideo.id)
  expect(simulated.source).toBe('date_rule')
  expect(simulated.mutated).toBe(false)

  // The QR/UUID/public link are immutable across all edits.
  const finalDetail = await page.request.get(`/api/ar-content/${content.id}`)
  expect(finalDetail.ok()).toBeTruthy()
  const after = await finalDetail.json()
  expect(after.unique_id).toBe(uniqueId)
  expect(after.public_url || after.unique_link).toBeTruthy()
  expect(new URL(after.public_url || after.unique_link, page.url()).href).toBe(publicUrl)
})
