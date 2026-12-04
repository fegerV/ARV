import { expect, test, type Page } from '@playwright/test'

/**
 * Walks every Admin v2 route, clicks the safe controls on
 * each page and fails on uncaught exceptions, console errors or 5xx responses.
 * Destructive actions (delete/archive/create) are never triggered.
 */

const ROUTES: Array<{ path: string; heading: string | RegExp }> = [
  { path: '/admin-v2', heading: 'Панель управления' },
  { path: '/admin-v2/companies', heading: 'Компании' },
  { path: '/admin-v2/projects', heading: 'Проекты' },
  { path: '/admin-v2/content', heading: 'AR-контент' },
  { path: '/admin-v2/content/new', heading: /Создание AR-контента|AR-контент/ },
  { path: '/admin-v2/videos', heading: 'Видеотека' },
  { path: '/admin-v2/calendar', heading: 'Календарь историй' },
  { path: '/admin-v2/analytics', heading: 'Аналитика' },
  { path: '/admin-v2/notifications', heading: 'Уведомления' },
  { path: '/admin-v2/storage', heading: 'Хранилище' },
  { path: '/admin-v2/backups', heading: 'Резервные копии' },
  { path: '/admin-v2/logs', heading: 'Журнал системы' },
  { path: '/admin-v2/settings', heading: 'Настройки' },
  { path: '/admin-v2/does-not-exist', heading: 'Страница не найдена' },
]

async function login(page: Page) {
  await page.goto('/admin/login')
  await page.locator('#email, input[name="username"]').first().fill('admin@vertexar.com')
  await page.locator('#password, input[name="password"]').first().fill('admin123')
  await page.locator('form button[type="submit"], form input[type="submit"]').first().click()
  await expect(page).toHaveURL(/\/admin-v2|\/admin\/?$/)
}

test('every admin page renders, and its controls respond', async ({ page }) => {
  const problems: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') problems.push(`console: ${message.text()}`)
  })
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`))
  page.on('response', (response) => {
    const status = response.status()
    if (status >= 500) problems.push(`http ${status}: ${response.url()}`)
  })

  await login(page)

  for (const route of ROUTES) {
    await page.goto(route.path)
    const heading = page.locator('main h1, main .page-state strong').first()
    await expect(heading, `heading on ${route.path}`).toContainText(route.heading as string)
    await page.screenshot({ path: `test-results/audit${route.path.replace(/\//g, '_')}.png`, fullPage: true })
  }

  // Theme toggle must flip the document class both ways.
  await page.goto('/admin-v2')
  const html = page.locator('html')
  const before = await html.getAttribute('class')
  await page.getByRole('button', { name: /Светлая тема|Тёмная тема/ }).click()
  expect(await html.getAttribute('class'), 'theme toggle changes the root class').not.toBe(before)
  await page.getByRole('button', { name: /Светлая тема|Тёмная тема/ }).click()

  // User menu: opens, closes on outside click, closes on Escape.
  const userButton = page.locator('.user-button')
  await userButton.click()
  await expect(page.locator('.user-menu')).toBeVisible()
  await page.locator('main h1').click()
  await expect(page.locator('.user-menu')).toHaveCount(0)
  await userButton.click()
  await expect(page.locator('.user-menu')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.user-menu')).toHaveCount(0)

  // Command palette: opens with the shortcut, closes with Escape.
  await page.keyboard.press('Control+k')
  await expect(page.locator('.command')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.command')).toHaveCount(0)

  // Sidebar navigation reaches every module.
  for (const [label, expected] of [
    ['Компании', 'Компании'], ['Проекты', 'Проекты'], ['AR-контент', 'AR-контент'],
    ['Видеотека', 'Видеотека'], ['Календарь', 'Календарь историй'],
    ['Аналитика', 'Аналитика'], ['Уведомления', 'Уведомления'],
    ['Хранилище', 'Хранилище'], ['Резервные копии', 'Резервные копии'],
    ['Журнал системы', 'Журнал системы'], ['Настройки', 'Настройки'],
  ] as const) {
    await page.locator('.sidebar-nav a', { hasText: label }).first().click()
    await expect(page.locator('main h1').first()).toContainText(expected)
  }

  // Content list: view switch, sorting, filters and chips.
  await page.goto('/admin-v2/content')
  await page.getByRole('button', { name: 'Карточки' }).click()
  await expect(page.locator('.content-cards, .page-state')).toHaveCount(1)
  await page.getByRole('button', { name: 'Таблица' }).click()
  await expect(page.locator('table.data-table, .page-state')).toHaveCount(1)
  if (await page.locator('table.data-table').count()) {
    for (const column of ['Заказ', 'Просмотры', 'Создан']) {
      await page.getByRole('button', { name: column, exact: true }).click()
    }
  } else {
    // An empty list must still offer the next action instead of a dead end.
    await expect(page.getByRole('link', { name: 'Создать материал' }).first()).toBeVisible()
  }
  await page.locator('.toolbar select').first().selectOption({ index: 1 })
  await expect(page.locator('.filter-chip').first()).toBeVisible()
  await page.locator('.filter-chip button').first().click()
  await expect(page.locator('.filter-chip')).toHaveCount(0)

  // Calendar: an inverted range must explain itself instead of doing nothing.
  await page.goto('/admin-v2/calendar')
  await page.locator('.toolbar input[type="date"]').first().fill('2026-12-20')
  await page.locator('.toolbar input[type="date"]').nth(1).fill('2026-12-01')
  await page.getByRole('button', { name: 'Показать' }).click()
  await expect(page.locator('.alert-error')).toContainText('период не применён')

  // Settings: switching a dirty section asks before discarding the edit.
  await page.goto('/admin-v2/settings')
  const firstField = page.locator('.settings-fields input').first()
  const original = await firstField.inputValue()
  await firstField.fill(`${original}-audit`)
  await page.locator('.settings-nav button').nth(1).click()
  await expect(page.locator('.modal')).toBeVisible()
  await page.getByRole('button', { name: 'Отмена' }).click()
  await expect(page.locator('.settings-fields input').first()).toHaveValue(`${original}-audit`)
  await page.getByRole('button', { name: 'Сбросить раздел' }).click()

  // Notifications: the read filter is a real toggle.
  await page.goto('/admin-v2/notifications')
  await page.getByRole('button', { name: /Непрочитанные|Непрочитан/ }).first().click()
  await page.getByRole('button', { name: 'Все', exact: true }).click()

  // Content detail: every tab renders its own panels and the refresh works.
  const firstContent = await page.request.get('/api/ar-content?page_size=1')
  const contentItems = (await firstContent.json()).items as Array<{ id: number }>
  if (contentItems.length) {
    await page.goto(`/admin-v2/content/${contentItems[0].id}`)
    await expect(page.locator('.content-hero h1')).toBeVisible()
    await page.screenshot({ path: 'test-results/audit_detail_overview.png', fullPage: true })
    for (const tab of ['Видео', 'Ротация', 'Обзор']) {
      await page.getByRole('button', { name: new RegExp(`^${tab}`) }).first().click()
      await expect(page.locator('.detail-tab.active')).toContainText(tab)
      await page.screenshot({ path: `test-results/audit_detail_${tab}.png`, fullPage: true })
    }
    await page.getByRole('button', { name: 'Обновить' }).first().click()
    await expect(page.locator('.content-hero h1')).toBeVisible()
  }

  expect(problems, `runtime problems:\n${problems.join('\n')}`).toEqual([])
})
