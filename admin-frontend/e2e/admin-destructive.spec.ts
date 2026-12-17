import { expect, test } from '@playwright/test'
import {
  QA_COMPANY_ID,
  QA_PROJECT_ID,
  apiDelete,
  apiPost,
  createCompany,
  createContent,
  createNotification,
  createProject,
  login,
  uniqueName,
  uploadExtraVideo,
} from './helpers'

/**
 * Exercises destructive Admin v2 controls.
 *
 * Every test creates its own throw-away company/project/content/video/
 * notification through the API, so scenarios are independent of each other
 * and never remove the shared seed fixtures used by the other specs.
 */
test.describe('destructive controls', () => {
  test.beforeEach(async ({ page }) => {
    await login(page)
  })

  test('project and company deletes remove the rows', async ({ page }) => {
    const companyName = uniqueName('QA Destructible')
    const projectName = uniqueName('QA Disposable Project')
    const company = await createCompany(page, companyName)
    const project = await createProject(page, company.id, projectName)

    await page.goto('/admin-v2/projects')
    const projectRow = page.locator('tr', { hasText: projectName })
    await projectRow.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить проект' }).click()
    await expect(page.locator('tr', { hasText: projectName })).toHaveCount(0)
    expect((await page.request.get(`/api/projects/${project.id}`)).status()).toBe(404)

    await page.goto('/admin-v2/companies')
    const companyRow = page.locator('tr', { hasText: companyName })
    await companyRow.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить компанию' }).click()
    await expect(page.locator('tr', { hasText: companyName })).toHaveCount(0)
    expect((await page.request.get(`/api/companies/${company.id}`)).status()).toBe(404)
  })

  test('a slow company delete cannot be submitted twice', async ({ page }) => {
    const companyName = uniqueName('QA Double Click')
    const projectName = uniqueName('QA Double Project')
    const company = await createCompany(page, companyName)
    const project = await createProject(page, company.id, projectName)

    await page.goto('/admin-v2/projects')
    const projectRow = page.locator('tr', { hasText: projectName })
    await projectRow.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить проект' }).click()
    await expect(page.locator('tr', { hasText: projectName })).toHaveCount(0)

    let deletes = 0
    await page.route(`**/api/companies/${company.id}`, async (route) => {
      if (route.request().method() === 'DELETE') {
        deletes += 1
        await new Promise((resolve) => setTimeout(resolve, 900))
      }
      await route.continue()
    })

    await page.goto('/admin-v2/companies')
    const row = page.locator('tr', { hasText: companyName })
    await row.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить компанию' }).click()

    // The row button must be unusable until the first request settles.
    await expect(row.getByRole('button', { name: 'Удалить' })).toBeDisabled()
    await expect(page.locator('tr', { hasText: companyName })).toHaveCount(0)

    expect(deletes, 'double-click must not issue two DELETE requests').toBe(1)
  })

  test('archive then delete a story', async ({ page }) => {
    const content = await createContent(page, QA_COMPANY_ID, QA_PROJECT_ID, uniqueName('QA Archive'))

    await page.goto(`/admin-v2/content/${content.id}`)
    const archiveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(
          `/api/companies/${QA_COMPANY_ID}/projects/${QA_PROJECT_ID}/ar-content/${content.id}`,
        ) && response.request().method() === 'PUT',
    )
    await page.getByRole('button', { name: 'В архив' }).click()
    await page.getByRole('button', { name: 'В архив', exact: true }).last().click()
    expect((await archiveResponse).ok()).toBeTruthy()
    // The badge shows marker quality, so assert the persisted status and the
    // disabled archive control instead of a label that depends on the image.
    await expect(page.getByRole('button', { name: 'В архив', exact: true }).first()).toBeDisabled()
    const archived = await page.request.get(`/api/ar-content/${content.id}`)
    expect(archived.ok()).toBeTruthy()
    expect((await archived.json()).status).toBe('archived')

    await page.getByRole('button', { name: 'Удалить' }).first().click()
    await page.getByRole('button', { name: 'Удалить материал' }).click()
    await expect(page).toHaveURL(/\/admin-v2\/content\/?$/)
    expect((await page.request.get(`/api/ar-content/${content.id}`)).status()).toBe(404)
  })

  test('video, rotation schedule and notification deletes', async ({ page }) => {
    const content = await createContent(page, QA_COMPANY_ID, QA_PROJECT_ID, uniqueName('QA Media'))
    const extra = await uploadExtraVideo(page, content.id, 'test_video.mp4')

    await page.goto(`/admin-v2/content/${content.id}`)
    await page.getByRole('button', { name: /^Видео/ }).first().click()
    const videoRow = page.locator('.video-card', { hasText: 'test_video.mp4' })
    await videoRow.getByRole('button', { name: 'Удалить видео' }).click()
    await page.getByRole('button', { name: 'Удалить видео', exact: true }).last().click()
    await expect(page.locator('.video-card', { hasText: 'test_video.mp4' })).toHaveCount(0)
    expect(extra.id).toBeGreaterThan(0)

    const scheduleResponse = await apiPost(page, `/api/rotation/ar-content/${content.id}`, {
      data: { rotation_type: 'sequential', name: 'QA rotation', is_active: true },
    })
    expect(scheduleResponse.ok(), await scheduleResponse.text()).toBeTruthy()
    const schedule = await scheduleResponse.json()
    expect(schedule.id).toBeGreaterThan(0)

    // The schedule was created outside the SPA, so its query cache is stale.
    await page.reload()
    await page.getByRole('button', { name: /^Ротация/ }).first().click()
    await page.locator('.rotation-header-actions').getByRole('button', { name: 'Удалить' }).click()
    const deletion = page.waitForResponse(
      (response) =>
        response.url().includes(`/api/rotation/${schedule.id}`) &&
        response.request().method() === 'DELETE',
      { timeout: 15000 },
    )
    await page.getByRole('button', { name: 'Удалить расписание' }).click()
    await deletion
    const rotation = await page.request.get(`/api/admin-v2/ar-content/${content.id}/rotation`)
    expect((await rotation.json()).schedule).toBeNull()

    const notificationText = uniqueName('QA notification')
    const notification = await createNotification(page, notificationText, {
      arContentId: content.id,
    })
    expect(notification.id).toBeGreaterThan(0)
    await page.goto('/admin-v2/notifications')
    const notificationRow = page.locator('article', { hasText: notificationText })
    await notificationRow.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить', exact: true }).last().click()
    await expect(page.locator('article', { hasText: notificationText })).toHaveCount(0)
    expect((await apiDelete(page, `/api/notifications/${notification.id}`)).status()).toBe(404)
  })
})
