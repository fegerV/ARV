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

  const photo = await readFile(path.join(repoRoot, 'test_data', 'valid_test_image.png'))
  const firstVideo = await readFile(path.join(repoRoot, 'test_data', 'test_video.mp4'))
  const created = await apiPost(page, `/api/companies/${company.id}/projects/${project.id}/ar-content`, {
    multipart: {
      duration_years: '1',
      auto_enhance: 'false',
      customer_name: 'Playwright QA',
      photo_file: { name: 'marker.png', mimeType: 'image/png', buffer: photo },
      video_file: { name: 'story.mp4', mimeType: 'video/mp4', buffer: firstVideo },
    },
  })
  expect(created.ok(), await created.text()).toBeTruthy()
  const content = await created.json()
  expect(content.qr_code_url).toBeTruthy()

  const uniqueId = String(content.public_link).split('/').pop()
  const manifest = await page.request.get(`/api/viewer/ar/${uniqueId}/manifest`)
  expect(manifest.ok(), await manifest.text()).toBeTruthy()
  const firstManifest = await manifest.json()
  expect(firstManifest.manifest_version).toBe('1')
  expect(firstManifest.video.id).toBeGreaterThan(0)

  const qrSvg = await page.request.get(`/api/ar-content/${content.id}/qr-code.svg`)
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

  const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString().slice(0, 10)
  const rule = await apiPost(page, `/api/rotation/ar-content/${content.id}`, {
    data: {
      rotation_type: 'date_specific',
      default_video_id: String(firstManifest.video.id),
      date_rules: JSON.stringify([{ date: tomorrow, video_id: newVideo.id, recurring: false }]),
      video_sequence: '[]',
      is_active: 'true',
    },
  })
  expect(rule.ok(), await rule.text()).toBeTruthy()

  const simulation = await apiPost(page, `/api/admin-v2/ar-content/${content.id}/playback-simulate`, {
    data: { at: `${tomorrow}T12:00:00`, timezone: 'Asia/Yekaterinburg' },
  })
  expect(simulation.ok(), await simulation.text()).toBeTruthy()
  expect((await simulation.json()).video_id).toBe(newVideo.id)

  // The QR/UUID/public link are immutable across all edits.
  const detail = await page.request.get(`/api/ar-content/${content.id}`)
  expect(detail.ok()).toBeTruthy()
  const after = await detail.json()
  expect(after.unique_id).toBe(uniqueId)
  expect(after.public_link).toBe(content.public_link)
})
