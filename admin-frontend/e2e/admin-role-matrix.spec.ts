import { expect, test } from '@playwright/test'
import { OTHER_CONTENT_ID, QA_PASSWORD, login } from './helpers'

/**
 * Verifies that Admin v2 hides management controls from roles that do not
 * own them, and that the router denies super-admin-only and manage-only
 * pages. Uses the disposable QA backend seeded with two companies.
 */
test('reader role sees no management controls and cannot reach manage pages', async ({ page }) => {
  const problems: string[] = []
  page.on('pageerror', (error) => problems.push(error.message))
  page.on('response', (response) => {
    if (response.status() >= 500) problems.push(`http ${response.status()}: ${response.url()}`)
  })

  await login(page, 'user1@vertexar.com', QA_PASSWORD)

  await page.goto('/admin-v2/companies')
  await expect(page.getByRole('button', { name: 'Добавить компанию' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Редактировать' })).toHaveCount(0)

  await page.goto('/admin-v2/projects')
  await expect(page.getByRole('button', { name: 'Новый проект' })).toHaveCount(0)

  await page.goto('/admin-v2/storage')
  await expect(page.getByRole('button', { name: 'Добавить подключение' })).toHaveCount(0)

  await page.goto('/admin-v2/content/1')
  await expect(page.locator('.hero-actions')).toHaveCount(0)
  await expect(page.locator('.upload-button')).toHaveCount(0)

  for (const path of ['/admin-v2/content/new', '/admin-v2/settings', '/admin-v2/backups', '/admin-v2/logs']) {
    await page.goto(path)
    await expect(page, `${path} must redirect`).toHaveURL(/\/admin-v2\/?$/)
  }

  expect(problems, problems.join('\n')).toEqual([])
})

test('editor can manage content and projects but not companies or settings', async ({ page }) => {
  await login(page, 'editor1@vertexar.com', QA_PASSWORD)

  await page.goto('/admin-v2/companies')
  await expect(page.getByRole('button', { name: 'Добавить компанию' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Редактировать' })).toHaveCount(0)

  await page.goto('/admin-v2/projects')
  await expect(page.getByRole('button', { name: 'Новый проект' }).first()).toBeVisible()

  await page.goto('/admin-v2/content/new')
  await expect(page.locator('main h1')).toContainText('AR-контент')

  await page.goto('/admin-v2/content/1')
  await expect(page.locator('.hero-actions')).toBeVisible()
  await expect(page.locator('.upload-button').first()).toBeVisible()

  await page.goto('/admin-v2/settings')
  await expect(page).toHaveURL(/\/admin-v2\/?$/)
})

test('tenant admin sees only own company and no global pages', async ({ page }) => {
  await login(page, 'admin2@otherar.test', QA_PASSWORD)

  await page.goto('/admin-v2/companies')
  await expect(page.locator('main')).toContainText('Other AR')
  await expect(page.locator('main')).not.toContainText('Vertex AR')

  await page.goto(`/admin-v2/content/${OTHER_CONTENT_ID}`)
  await expect(page.locator('.content-hero h1')).toBeVisible()

  await page.goto('/admin-v2/backups')
  await expect(page).toHaveURL(/\/admin-v2\/?$/)
})
