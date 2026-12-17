import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, type APIRequestContext, type Page } from '@playwright/test'

/**
 * Shared helpers for the Admin v2 browser tests.
 *
 * The disposable backend is prepared by scripts/testing/seed_e2e.py:
 * companies V-Portal (1) / Other AR (2), projects E2E QA (1) / Other Project
 * (2), AR content 1 and 2, and users of every role.
 */
export const ADMIN_EMAIL = 'admin@vertexar.com'
export const ADMIN_PASSWORD = 'admin123'
export const QA_PASSWORD = 'Qa12345!'
export const QA_COMPANY_ID = 1
export const QA_PROJECT_ID = 1
export const OTHER_COMPANY_ID = 2
export const OTHER_PROJECT_ID = 2
export const OTHER_CONTENT_ID = 2

export const TEST_DATA_DIR = path.resolve(process.cwd(), '..', 'test_data')

/** Log in through the HTML login form and wait for the Admin v2 shell. */
export async function login(
  page: Page,
  email: string = ADMIN_EMAIL,
  password: string = ADMIN_PASSWORD,
): Promise<void> {
  await page.context().clearCookies()
  await page.goto('/admin/login?next=/admin-v2')
  await page.locator('#email, input[name="username"]').first().fill(email)
  await page.locator('#password, input[name="password"]').first().fill(password)
  await page.locator('form button[type="submit"], form input[type="submit"]').first().click()
  await expect(page).toHaveURL(/\/admin-v2/)
}

/** Current CSRF token issued by the backend cookie. */
export async function csrfToken(page: Page): Promise<string> {
  const cookies = await page.context().cookies()
  return cookies.find((cookie) => cookie.name === 'csrf_token')?.value || ''
}

type RequestOptions = Parameters<APIRequestContext['post']>[1]

async function withCsrf(page: Page, options: RequestOptions = {}): Promise<RequestOptions> {
  return {
    ...options,
    headers: {
      ...(options?.headers || {}),
      'X-CSRF-Token': await csrfToken(page),
    },
  }
}

export async function apiPost(page: Page, url: string, options: RequestOptions = {}) {
  return page.request.post(url, await withCsrf(page, options))
}

export async function apiPatch(page: Page, url: string, options: RequestOptions = {}) {
  return page.request.patch(url, await withCsrf(page, options))
}

export async function apiDelete(page: Page, url: string, options: RequestOptions = {}) {
  return page.request.delete(url, await withCsrf(page, options))
}

let sequence = 0

/** Unique, human-readable fixture name so parallel or repeated runs never clash. */
export function uniqueName(prefix: string): string {
  sequence += 1
  return `${prefix} ${Date.now().toString(36)}-${process.pid.toString(36)}-${sequence}`
}

export async function createCompany(page: Page, name: string): Promise<{ id: number; name: string }> {
  const response = await apiPost(page, '/api/companies', {
    data: { name, status: 'active' },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  const body = await response.json()
  return { id: Number(body.id), name }
}

export async function createProject(
  page: Page,
  companyId: number,
  name: string,
): Promise<{ id: number; name: string; companyId: number }> {
  const response = await apiPost(page, '/api/projects', {
    data: { company_id: companyId, name, status: 'active' },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  const body = await response.json()
  return { id: Number(body.id), name, companyId }
}

export async function createContent(
  page: Page,
  companyId: number,
  projectId: number,
  customerName = 'QA Customer',
): Promise<{ id: number; unique_id: string; order_number: string }> {
  const photo = await readFile(path.join(TEST_DATA_DIR, 'valid_test_image.png'))
  const video = await readFile(path.join(TEST_DATA_DIR, 'test_video.mp4'))
  const response = await apiPost(
    page,
    `/api/companies/${companyId}/projects/${projectId}/ar-content`,
    {
      multipart: {
        photo_file: { name: 'valid_test_image.png', mimeType: 'image/png', buffer: photo },
        video_file: { name: 'test_video.mp4', mimeType: 'video/mp4', buffer: video },
        customer_name: customerName,
        duration_years: '30',
        auto_enhance: 'false',
      },
      timeout: 60_000,
    },
  )
  expect(response.ok(), await response.text()).toBeTruthy()
  return response.json()
}

export async function uploadExtraVideo(
  page: Page,
  contentId: number,
  filename: string,
): Promise<{ id: number; title?: string; filename?: string }> {
  const video = await readFile(path.join(TEST_DATA_DIR, 'test_video.mp4'))
  const response = await apiPost(page, `/api/videos/ar-content/${contentId}/videos`, {
    multipart: {
      videos: { name: filename, mimeType: 'video/mp4', buffer: video },
    },
    timeout: 60_000,
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  const body = await response.json()
  const created = Array.isArray(body.videos) ? body.videos[0] : body
  expect(created?.id, `uploaded video id missing: ${JSON.stringify(body)}`).toBeGreaterThan(0)
  return created
}

export async function createNotification(
  page: Page,
  message: string,
  options: { companyId?: number; projectId?: number; arContentId?: number } = {},
): Promise<{ id: number; message: string }> {
  const response = await apiPost(page, '/api/notifications', {
    data: {
      notification_type: 'system_test',
      subject: message,
      message,
      company_id: options.companyId ?? QA_COMPANY_ID,
      project_id: options.projectId ?? QA_PROJECT_ID,
      ar_content_id: options.arContentId ?? null,
      metadata: { is_read: false },
    },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  return response.json()
}
