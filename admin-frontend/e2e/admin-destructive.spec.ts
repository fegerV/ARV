import { expect, test, type Page } from '@playwright/test'

/**
 * Exercises destructive Admin v2 controls against the disposable QA backend.
 * All fixtures are seeded in test_vertex_ar.db and are safe to delete.
 */
const PASSWORD = 'admin123'

async function login(page: Page) {
  await page.goto('/admin/login?next=/admin-v2')
  await page.locator('#email, input[name="username"]').first().fill('admin@vertexar.com')
  await page.locator('#password, input[name="password"]').first().fill(PASSWORD)
  await page.locator('form button[type="submit"], form input[type="submit"]').first().click()
  await expect(page).toHaveURL(/\/admin-v2/)
}

test.describe.serial('destructive controls', () => {
  test.beforeEach(async ({ page }) => {
    await login(page)
  })

  test('project and company deletes remove the rows', async ({ page }) => {
    await page.goto('/admin-v2/projects')
    const project = page.locator('tr', { hasText: 'QA Disposable Project' })
    await project.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить проект' }).click()
    await expect(page.locator('tr', { hasText: 'QA Disposable Project' })).toHaveCount(0)
    expect((await page.request.get('/api/projects/3')).status()).toBe(404)

    await page.goto('/admin-v2/companies')
    const company = page.locator('tr', { hasText: 'QA Destructible' })
    await company.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить компанию' }).click()
    await expect(page.locator('tr', { hasText: 'QA Destructible' })).toHaveCount(0)
    expect((await page.request.get('/api/companies/3')).status()).toBe(404)
  })

  test('a slow company delete cannot be submitted twice', async ({ page }) => {
    await page.goto('/admin-v2/projects')
    const project = page.locator('tr', { hasText: 'QA Double Project' })
    await project.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить проект' }).click()
    await expect(page.locator('tr', { hasText: 'QA Double Project' })).toHaveCount(0)

    let deletes = 0
    await page.route('**/api/companies/4', async (route) => {
      if (route.request().method() === 'DELETE') {
        deletes += 1
        await new Promise((resolve) => setTimeout(resolve, 900))
      }
      await route.continue()
    })

    await page.goto('/admin-v2/companies')
    const row = page.locator('tr', { hasText: 'QA Double Click' })
    await row.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить компанию' }).click()

    // The row button must be unusable until the first request settles.
    await expect(row.getByRole('button', { name: 'Удалить' })).toBeDisabled()
    await expect(page.locator('tr', { hasText: 'QA Double Click' })).toHaveCount(0)

    expect(deletes, 'double-click must not issue two DELETE requests').toBe(1)
  })

  test('archive then delete a story', async ({ page }) => {
    await page.goto('/admin-v2/content/2')
    await page.getByRole('button', { name: 'В архив' }).click()
    await page.getByRole('button', { name: 'В архив', exact: true }).last().click()
    await expect(page.locator('.content-hero')).toContainText('В архиве', { timeout: 10000 })

    await page.getByRole('button', { name: 'Удалить' }).first().click()
    await page.getByRole('button', { name: 'Удалить материал' }).click()
    await expect(page).toHaveURL(/\/admin-v2\/content\/?$/)
    expect((await page.request.get('/api/ar-content/2')).status()).toBe(404)
  })

  test('video, rotation schedule and notification deletes', async ({ page }) => {
    await page.goto('/admin-v2/content/1')
    await page.getByRole('button', { name: /^Видео/ }).first().click()
    const videoRow = page.locator('.video-card', { hasText: 'test_video.mp4' })
    await videoRow.getByRole('button', { name: 'Удалить видео' }).click()
    await page.getByRole('button', { name: 'Удалить видео', exact: true }).last().click()
    await expect(page.locator('.video-card', { hasText: 'test_video.mp4' })).toHaveCount(0)

    const csrf = (await page.context().cookies()).find((cookie) => cookie.name === 'csrf_token')?.value || ''
    const created = await page.request.post('/api/rotation/ar-content/1', {
      headers: { 'X-CSRF-Token': csrf },
      data: { rotation_type: 'sequential', name: 'QA rotation', is_active: true },
    })
    expect(created.status()).toBe(200)
    // The schedule was created outside the SPA, so its query cache is stale.
    await page.reload()
    await page.getByRole('button', { name: /^Ротация/ }).first().click()
    await page.locator('.rotation-header-actions').getByRole('button', { name: 'Удалить' }).click()
    const deletion = page.waitForResponse(
      (response) => response.url().includes('/api/rotation/1') && response.request().method() === 'DELETE',
      { timeout: 15000 },
    )
    await page.getByRole('button', { name: 'Удалить расписание' }).click()
    await deletion
    const rotation = await page.request.get('/api/admin-v2/ar-content/1/rotation')
    expect((await rotation.json()).schedule).toBeNull()

    await page.goto('/admin-v2/notifications')
    const notification = page.locator('article', { hasText: 'QA тест' })
    await notification.getByRole('button', { name: 'Удалить' }).click()
    await page.getByRole('button', { name: 'Удалить', exact: true }).last().click()
    await expect(page.locator('article', { hasText: 'QA тест' })).toHaveCount(0)
  })
})
