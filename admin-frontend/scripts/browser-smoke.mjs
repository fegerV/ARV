import { spawn } from 'node:child_process'
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'

const baseUrl = (process.env.ARV_QA_BASE_URL || 'http://127.0.0.1:8765').replace(/\/$/, '')
const email = process.env.ARV_QA_EMAIL || 'admin@vertexar.com'
const password = process.env.ARV_QA_PASSWORD || process.env.ADMIN_DEFAULT_PASSWORD
const outputDir = path.resolve(process.env.ARV_QA_OUTPUT_DIR || '../artifacts/admin-v2-qa')
const chromePath = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'
const debugPort = Number(process.env.ARV_QA_DEBUG_PORT || 9333)

if (!password) throw new Error('Set ARV_QA_PASSWORD (or load ADMIN_DEFAULT_PASSWORD from a disposable test environment)')

const cookies = new Map()
const interceptedResponses = new Map()

function jsonResponse(status, detail) {
  return {
    status,
    headers: [{ name: 'Content-Type', value: 'application/json' }],
    body: Buffer.from(JSON.stringify({ detail })).toString('base64'),
  }
}

function absorbCookies(response) {
  const values = response.headers.getSetCookie?.() || []
  for (const value of values) {
    const first = value.split(';', 1)[0]
    const separator = first.indexOf('=')
    if (separator > 0) cookies.set(first.slice(0, separator), first.slice(separator + 1))
  }
}

function cookieHeader() {
  return [...cookies].map(([name, value]) => `${name}=${value}`).join('; ')
}

async function authenticate() {
  const loginPage = await fetch(`${baseUrl}/admin/login?next=/admin-v2`, { redirect: 'manual' })
  absorbCookies(loginPage)
  if (!loginPage.ok) throw new Error(`Login page returned ${loginPage.status}`)

  const form = new URLSearchParams({ username: email, password })
  const response = await fetch(`${baseUrl}/admin/login-form`, {
    method: 'POST',
    redirect: 'manual',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
      Cookie: cookieHeader(),
    },
    body: form,
  })
  absorbCookies(response)
  if (response.status !== 303 || !cookies.has('access_token')) {
    throw new Error(`Login failed: expected 303 with access cookie, received ${response.status}`)
  }
}

async function qaApi(pathname, options = {}) {
  const headers = new Headers(options.headers)
  headers.set('Cookie', cookieHeader())
  if (options.method && !['GET', 'HEAD', 'OPTIONS'].includes(options.method.toUpperCase())) {
    headers.set('X-CSRF-Token', cookies.get('csrf_token') || '')
  }
  const response = await fetch(`${baseUrl}${pathname}`, { ...options, headers })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new Error(`${options.method || 'GET'} ${pathname} returned ${response.status}: ${JSON.stringify(payload)}`)
  return payload
}

async function ensureQaFixture() {
  console.error('[qa] disposable AR fixture')
  const existing = await qaApi('/api/ar-content?page=1&page_size=1')
  let content = existing.items?.[0]

  if (!content) {
    const companyOptions = await qaApi('/api/admin-v2/options/companies')
    const company = companyOptions.items?.[0]
    if (!company) throw new Error('Disposable QA database has no company')

    const projectOptions = await qaApi(`/api/admin-v2/options/projects?company_id=${company.id}`)
    let project = projectOptions.items?.[0]
    if (!project) {
      project = await qaApi('/api/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ company_id: company.id, name: 'Admin v2 QA' }),
      })
    }

    const form = new FormData()
    form.set('company_id', String(company.id))
    form.set('project_id', String(project.id))
    form.set('customer_name', 'Admin v2 QA')
    form.set('duration_years', '1')
    form.set('photo_file', new Blob([await readFile(path.resolve('../test_data/valid_test_image.png'))], { type: 'image/png' }), 'qa-marker.png')
    form.set('video_file', new Blob([await readFile(path.resolve('../test_data/test_video.mp4'))], { type: 'video/mp4' }), 'qa-video-1.mp4')
    content = await qaApi('/api/ar-content', { method: 'POST', body: form })
  }

  const videos = await qaApi(`/api/videos/ar-content/${content.id}/videos?include_schedules=true`)
  if (videos.length < 2) {
    const form = new FormData()
    form.append('videos', new Blob([await readFile(path.resolve('../test_data/test_video.mp4'))], { type: 'video/mp4' }), 'qa-video-2.mp4')
    await qaApi(`/api/videos/ar-content/${content.id}/videos`, { method: 'POST', body: form })
  }

  return { id: Number(content.id), orderNumber: content.order_number }
}

class CdpClient {
  constructor(socket) {
    this.socket = socket
    this.sequence = 0
    this.pending = new Map()
    this.listeners = new Map()
    socket.addEventListener('message', (event) => {
      const message = JSON.parse(event.data)
      if (message.id) {
        const callback = this.pending.get(message.id)
        if (!callback) return
        this.pending.delete(message.id)
        if (message.error) callback.reject(new Error(message.error.message))
        else callback.resolve(message.result)
        return
      }
      for (const callback of this.listeners.get(message.method) || []) callback(message.params)
    })
  }

  send(method, params = {}) {
    const id = ++this.sequence
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.socket.send(JSON.stringify({ id, method, params }))
    })
  }

  on(method, callback) {
    const listeners = this.listeners.get(method) || []
    listeners.push(callback)
    this.listeners.set(method, listeners)
  }
}

async function waitForChrome() {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${debugPort}/json/version`)
      if (response.ok) return
    } catch {
      // Chrome is still starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error('Chrome DevTools endpoint did not start')
}

async function waitForApp(cdp, expectedText, attemptsTotal = 250) {
  for (let attempt = 0; attempt < attemptsTotal; attempt += 1) {
    const result = await cdp.send('Runtime.evaluate', {
      expression: `document.querySelector('main h1')?.innerText.includes(${JSON.stringify(expectedText)}) === true`,
      returnByValue: true,
    })
    if (result.result.value === true) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  const diagnostic = await cdp.send('Runtime.evaluate', {
    expression: `({
      path: location.pathname,
      title: document.title,
      heading: document.querySelector('main h1')?.innerText || '',
      text: document.body?.innerText?.slice(0, 800) || '',
      html: document.querySelector('#app')?.innerHTML?.slice(0, 800) || '',
      errors: window.__qaErrors || []
    })`,
    returnByValue: true,
  })
  throw new Error(`Page did not render expected text: ${expectedText}\n${JSON.stringify(diagnostic.result.value, null, 2)}`)
}

async function waitForData(cdp) {
  for (let attempt = 0; attempt < 200; attempt += 1) {
    const result = await cdp.send('Runtime.evaluate', {
      expression: `({
        loading: [...document.querySelectorAll('.page-state strong')].some((node) => node.innerText === 'Загружаем данные')
          || document.querySelectorAll('.skeleton').length > 0,
        error: document.querySelector('.page-state.state-error')?.innerText || ''
      })`,
      returnByValue: true,
    })
    if (result.result.value.error) throw new Error(result.result.value.error)
    if (!result.result.value.loading) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error('Page data did not settle within 20 seconds')
}

async function inspectPage(cdp, { route, expectedText, screenshot, width, height, mobile }) {
  console.error(`[qa] ${route} (${mobile ? 'mobile' : 'desktop'})`)
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile,
  })
  await cdp.send('Page.navigate', { url: `${baseUrl}${route}` })
  await waitForApp(cdp, expectedText)
  await waitForData(cdp)
  await new Promise((resolve) => setTimeout(resolve, 250))

  const metrics = await cdp.send('Runtime.evaluate', {
    expression: `({
      title: document.title,
      path: location.pathname,
      horizontalOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth
    })`,
    returnByValue: true,
  })
  const image = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile(path.join(outputDir, screenshot), Buffer.from(image.data, 'base64'))
  if (metrics.result.value.horizontalOverflow) {
    throw new Error(`${route} overflows horizontally: ${metrics.result.value.scrollWidth}px > ${metrics.result.value.width}px`)
  }
  return metrics.result.value
}

async function evaluate(cdp, expression) {
  const result = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  return result.result.value
}

async function pressKey(cdp, key, extra = '') {
  await cdp.send('Runtime.evaluate', {
    expression: `window.dispatchEvent(new KeyboardEvent('keydown', { key: ${JSON.stringify(key)}, ${extra} bubbles: true }))`,
  })
}

async function waitUntil(cdp, expression, label, attempts = 250) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (await evaluate(cdp, expression)) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Timed out waiting for: ${label}`)
}

async function waitForNetworkRequest(requests, fromIndex, fragment, label, attempts = 80) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (requests.slice(fromIndex).some((url) => url.includes(fragment))) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Timed out waiting for request: ${label}`)
}

async function setNativeInput(cdp, selector, value, prototype = 'HTMLSelectElement', event = 'change') {
  return evaluate(cdp, `(() => {
    const field = document.querySelector(${JSON.stringify(selector)});
    if (!field) return false;
    const setter = Object.getOwnPropertyDescriptor(${prototype}.prototype, 'value').set;
    setter.call(field, ${JSON.stringify(value)});
    field.dispatchEvent(new Event(${JSON.stringify(event)}, { bubbles: true }));
    return true;
  })()`)
}

async function waitForToast(cdp, text) {
  await waitUntil(
    cdp,
    `[...document.querySelectorAll('.toast span')].some((node) => node.innerText.includes(${JSON.stringify(text)}))`,
    `toast: ${text}`,
  )
}

async function waitForDetailIdle(cdp) {
  for (let attempt = 0; attempt < 300; attempt += 1) {
    if (await evaluate(cdp, `document.querySelector('.detail-refresh')?.disabled !== true`)) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  const state = await evaluate(cdp, `({
    disabled: document.querySelector('.detail-refresh')?.disabled,
    toasts: [...document.querySelectorAll('.toast')].map((node) => node.innerText),
    main: document.querySelector('main')?.innerText.slice(0, 300),
  })`)
  throw new Error(`Detail actions never became idle: ${JSON.stringify(state)}`)
}

async function clickVideoAction(cdp, index, label) {
  return evaluate(cdp, `(() => {
    const card = document.querySelectorAll('.video-card')[${index}];
    const button = card && [...card.querySelectorAll('button')].find((node) => node.innerText.includes(${JSON.stringify(label)}));
    if (!button || button.disabled) return false;
    button.click();
    return true;
  })()`)
}

async function setFileInput(cdp, selector, file) {
  const documentNode = await cdp.send('DOM.getDocument')
  const query = await cdp.send('DOM.querySelector', { nodeId: documentNode.root.nodeId, selector })
  if (!query.nodeId) throw new Error(`File input not found: ${selector}`)
  await cdp.send('DOM.setFileInputFiles', { files: [file], nodeId: query.nodeId })
}

async function inspectInteractions(cdp) {
  console.error('[qa] command palette and modal interactions')
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2` })
  await waitForApp(cdp, 'Панель управления')
  await waitForData(cdp)

  // Command palette: hotkey, debounced search, keyboard navigation.
  await pressKey(cdp, 'k', 'ctrlKey: true,')
  await waitUntil(cdp, `Boolean(document.querySelector('.command'))`, 'command palette')
  await evaluate(cdp, `(() => {
    const input = document.querySelector('.command-input input');
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, 'Компании');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`)
  await waitUntil(cdp, `(() => { const nodes = [...document.querySelectorAll('.command-item')]; return nodes.length > 0 && nodes.length < 6 && nodes.some((node) => node.innerText.includes('Компании')); })()`, 'filtered command results')
  await pressKey(cdp, 'Enter')
  await waitUntil(cdp, `location.pathname === '/admin-v2/companies'`, 'palette navigation')
  await waitForApp(cdp, 'Компании')
  await waitForData(cdp)

  // Modal opens from the page action and closes with Escape.
  await evaluate(cdp, `(() => {
    const button = [...document.querySelectorAll('button')].find((node) => node.innerText.includes('Добавить компанию'));
    if (!button) return false;
    button.click();
    return true;
  })()`)
  await waitUntil(cdp, `Boolean(document.querySelector('.modal[role="dialog"]'))`, 'company modal')
  await pressKey(cdp, 'Escape')
  await waitUntil(cdp, `!document.querySelector('.modal[role="dialog"]')`, 'modal close')

  return { palette: true, modal: true }
}

async function inspectAnalytics(cdp, networkRequests) {
  console.error('[qa] analytics')
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false,
  })
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2/analytics` })
  await waitForApp(cdp, 'Аналитика')
  await waitForData(cdp)
  await waitUntil(
    cdp,
    `document.querySelectorAll('.stat-grid .stat-card').length === 4 && Boolean(document.querySelector('.analytics-grid .trend-chart svg'))`,
    'analytics content',
    200,
  )

  const rendered = await evaluate(cdp, `({
    stats: document.querySelectorAll('.stat-grid .stat-card').length,
    chart: Boolean(document.querySelector('.analytics-grid .trend-chart svg')),
    secondary: document.querySelectorAll('.analytics-secondary-grid .card').length,
    companies: document.querySelectorAll('.company-table tbody tr').length,
    companiesEmpty: [...document.querySelectorAll('.page-state strong')].some((node) => node.innerText.includes('Нет активности компаний')),
    top: document.querySelectorAll('.top-content-grid > a').length,
    topEmpty: [...document.querySelectorAll('.page-state strong')].some((node) => node.innerText.includes('Рейтинг пока не сформирован')),
    csv: [...document.querySelectorAll('button')].some((node) => node.innerText.includes('Экспорт CSV'))
  })`)
  if (
    rendered.stats !== 4 || !rendered.chart || rendered.secondary !== 2
    || (rendered.companies < 1 && !rendered.companiesEmpty)
    || (rendered.top < 1 && !rendered.topEmpty) || !rendered.csv
  ) {
    throw new Error(`Analytics page is missing content: ${JSON.stringify(rendered)}`)
  }

  const requestIndex = networkRequests.length
  if (!(await setNativeInput(cdp, '.period-select', '7'))) {
    throw new Error('Analytics period selector not found')
  }
  await waitForNetworkRequest(networkRequests, requestIndex, '/api/admin-v2/analytics?days=7', '7-day analytics request')
  await waitUntil(cdp, `document.querySelector('.analytics-meta')?.innerText.includes('Период: 7 дн.') === true`, '7-day analytics period')
  await screenshot(cdp, 'analytics-period-7d.png')

  const payload = await evaluate(cdp, `fetch('/api/admin-v2/analytics?days=7').then((response) => response.json())`)
  const today = new Date()
  const expectedDays = Array.from({ length: 7 }, (_, index) => new Date(Date.UTC(
    today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - (6 - index),
  )).toISOString().slice(0, 10))
  const actualDays = payload.daily.map((point) => point.day)
  const dailyViews = payload.daily.reduce((total, point) => total + point.views, 0)
  if (JSON.stringify(actualDays) !== JSON.stringify(expectedDays)) {
    throw new Error(`Analytics daily series is not continuous: ${JSON.stringify(actualDays)}`)
  }
  if (dailyViews !== payload.summary.views) {
    throw new Error(`Analytics summary/chart mismatch: ${dailyViews} !== ${payload.summary.views}`)
  }
  if (![payload.devices, payload.browsers, payload.device_models, payload.companies, payload.top_content].every(Array.isArray)) {
    throw new Error(`Analytics breakdown contract is invalid: ${JSON.stringify(payload)}`)
  }

  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 1, mobile: true,
  })
  await new Promise((resolve) => setTimeout(resolve, 400))
  const mobile = await evaluate(cdp, `({
    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    width: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth
  })`)
  if (mobile.overflow) {
    throw new Error(`Analytics overflows horizontally on mobile: ${mobile.scrollWidth}px > ${mobile.width}px`)
  }
  await screenshot(cdp, 'analytics-mobile.png')
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false,
  })

  return {
    cards: rendered.stats,
    chart: true,
    breakdowns: true,
    continuousDaily: true,
    periodSwitch: true,
    csv: true,
    mobile: true,
  }
}

async function screenshot(cdp, name) {
  const image = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile(path.join(outputDir, name), Buffer.from(image.data, 'base64'))
}

async function inspectArDetail(cdp, browserErrors, fixture) {
  console.error('[qa] AR content detail interactions')
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2/content/${fixture.id}` })
  try {
    await waitForApp(cdp, fixture.orderNumber, 200)
  } catch (error) {
    const debug = await evaluate(cdp, `({ path: location.pathname, main: document.querySelector('main')?.innerText.slice(0, 900), states: [...document.querySelectorAll('.page-state')].map((n) => n.innerText) })`)
    throw new Error(`${error.message}: ${JSON.stringify(debug)}; errors=${JSON.stringify([...new Set(browserErrors)].slice(-6))}`)
  }
  await waitForData(cdp)
  if (!(await evaluate(cdp, `document.querySelectorAll('.hero-metrics .metric-box').length >= 4`))) {
    throw new Error('Detail hero metrics did not render')
  }
  await screenshot(cdp, 'ar-detail-desktop.png')

  const clickTab = (label) => evaluate(cdp,
    `[...document.querySelectorAll('.detail-tab')].find((node) => node.innerText.includes(${JSON.stringify(label)}))?.click()`)

  await clickTab('Видео')
  await waitUntil(cdp, `document.querySelectorAll('.video-card').length >= 2`, 'video rows')
  await screenshot(cdp, 'ar-detail-videos.png')

  // Normalize the disposable DB to manual playback with the first video active.
  if (!(await evaluate(cdp, `document.querySelectorAll('.video-card')[0]?.querySelector('.mini-label')?.innerText.includes('Активное') === true`))) {
    await clickVideoAction(cdp, 0, 'Активное')
    await waitForToast(cdp, 'Активное видео обновлено')
    await waitForDetailIdle(cdp)
  }
  // A freshly created object is already in manual mode. Changing the select to
  // the same value fires no `change` event, so only assert the toast when a
  // real transition is needed.
  const playbackBefore = await evaluate(cdp, `document.querySelector('.playback-bar select')?.value || ''`)
  if (playbackBefore !== 'manual') {
    await setNativeInput(cdp, '.playback-bar select', 'manual')
    await waitForToast(cdp, 'Режим воспроизведения обновлён')
    await waitForDetailIdle(cdp)
  }

  // The Active badge must follow the selected video, not the rotation flag.
  await clickVideoAction(cdp, 1, 'Активное')
  await waitForToast(cdp, 'Активное видео обновлено')
  await waitForDetailIdle(cdp)
  await waitUntil(
    cdp,
    `document.querySelectorAll('.video-card')[1]?.querySelector('.mini-label')?.innerText.includes('Активное') === true`,
    'active badge on second video',
  )
  await setNativeInput(cdp, '.playback-bar select', 'sequential')
  await waitForToast(cdp, 'Режим воспроизведения обновлён')
  await waitForDetailIdle(cdp)
  await waitUntil(cdp, `document.querySelectorAll('.video-card input.switch:checked').length === 1`, 'sequential mode')
  await evaluate(cdp, `document.querySelectorAll('.video-card')[0]?.querySelector('input.switch')?.click()`)
  await waitForToast(cdp, 'Видео обновлено')
  await waitForDetailIdle(cdp)
  await waitUntil(cdp, `document.querySelectorAll('.video-card input.switch:checked').length === 2`, 'second rotation participant')
  await setNativeInput(cdp, '.playback-bar select', 'manual')
  await waitForDetailIdle(cdp)
  await waitUntil(
    cdp,
    `document.querySelectorAll('.video-card')[0]?.querySelector('.mini-label')?.innerText.includes('Активное') === true`,
    'manual mode restores first active video',
  )

  await clickTab('Ротация')
  if (!(await evaluate(cdp, `Boolean(document.querySelector('.rotation-form'))`))) {
    await evaluate(cdp, `[...document.querySelectorAll('button')].find((node) => node.innerText.includes('Создать расписание'))?.click()`)
    await waitForToast(cdp, 'Ротация сохранена')
    await waitForDetailIdle(cdp)
  }
  await waitUntil(cdp, `document.querySelectorAll('.calendar-day').length > 0`, 'rotation calendar')
  await screenshot(cdp, 'ar-detail-rotation.png')
  await setNativeInput(cdp, '.rotation-form input[type="number"]', '3', 'HTMLInputElement', 'input')
  await evaluate(cdp, `[...document.querySelectorAll('button')].find((node) => node.innerText.includes('Сохранить ротацию'))?.click()`)
  await waitForToast(cdp, 'Ротация сохранена')
  await waitForDetailIdle(cdp)

  // Simulator must answer from the real playback resolver without mutating.
  await evaluate(cdp, `(() => {
    const button = [...document.querySelectorAll('.simulator-controls button')]
      .find((node) => node.innerText.includes('Смоделировать'));
    if (!button || button.disabled) return false;
    button.click();
    return true;
  })()`)
  await waitUntil(cdp, `Boolean(document.querySelector('.simulator-result .simulator-reasons li'))`, 'playback simulation result')
  await screenshot(cdp, 'ar-detail-simulator.png')

  await clickTab('Обзор')
  await evaluate(cdp, `[...document.querySelectorAll('button')].find((node) => node.innerText.includes('Проверить'))?.click()`)
  await waitUntil(cdp, `Boolean(document.querySelector('.marker-facts'))`, 'marker validation')

  await setFileInput(cdp, '.marker-actions input[type="file"]', path.resolve('../storage/qa/portrait.png'))
  await waitForToast(cdp, 'Фото и маркер обновлены')
  await waitUntil(cdp, `Boolean(document.querySelector('.marker-facts'))`, 'marker facts after photo upload')

  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 1, mobile: true,
  })
  await new Promise((resolve) => setTimeout(resolve, 400))
  const mobile = await evaluate(cdp, `({
    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    width: document.documentElement.clientWidth,
    scrollWidth: document.documentElement.scrollWidth
  })`)
  if (mobile.overflow) {
    throw new Error(`AR detail overflows horizontally on mobile: ${mobile.scrollWidth}px > ${mobile.width}px`)
  }
  await screenshot(cdp, 'ar-detail-mobile.png')

  return {
    hero: true,
    videos: true,
    activeBadge: true,
    playbackModes: true,
    rotation: true,
    rotationSave: true,
    simulation: true,
    marker: true,
    photoUpload: true,
    mobile: true,
  }
}

async function inspectMobileMenu(cdp) {
  console.error('[qa] mobile navigation')
  await cdp.send('Runtime.evaluate', {
    expression: `document.querySelector('.mobile-menu')?.click()`,
  })
  await new Promise((resolve) => setTimeout(resolve, 250))
  const state = await cdp.send('Runtime.evaluate', {
    expression: `({
      open: document.querySelector('.sidebar')?.classList.contains('open') === true,
      overlay: Boolean(document.querySelector('.sidebar-overlay'))
    })`,
    returnByValue: true,
  })
  if (!state.result.value.open || !state.result.value.overlay) throw new Error('Mobile navigation did not open')
  const image = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile(path.join(outputDir, 'mobile-menu.png'), Buffer.from(image.data, 'base64'))
}

async function inspectOfflineBanner(cdp) {
  console.error('[qa] offline recovery state')
  await cdp.send('Network.emulateNetworkConditions', {
    offline: true,
    latency: 0,
    downloadThroughput: 0,
    uploadThroughput: 0,
    connectionType: 'none',
  })
  await evaluate(cdp, `window.dispatchEvent(new Event('offline'))`)
  await waitUntil(cdp, `Boolean(document.querySelector('.offline-banner'))`, 'offline banner')
  const message = await evaluate(cdp, `document.querySelector('.offline-banner')?.innerText || ''`)
  await screenshot(cdp, 'offline-banner.png')
  await cdp.send('Network.emulateNetworkConditions', {
    offline: false,
    latency: 0,
    downloadThroughput: -1,
    uploadThroughput: -1,
    connectionType: 'wifi',
  })
  await evaluate(cdp, `window.dispatchEvent(new Event('online'))`)
  await waitUntil(cdp, `!document.querySelector('.offline-banner')`, 'online recovery')
  return { visible: true, recovered: true, message }
}

async function inspectStartupFailure(cdp) {
  console.error('[qa] startup 500 recovery state')
  interceptedResponses.set('/api/admin-v2/bootstrap', jsonResponse(500, 'QA startup failure'))
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2` })
  await waitUntil(
    cdp,
    `location.pathname === '/admin-v2/unavailable' && Boolean(document.querySelector('.startup-error-card'))`,
    'startup recovery page',
  )
  const state = await evaluate(cdp, `({
    heading: document.querySelector('.startup-error-card h1')?.innerText || '',
    retry: [...document.querySelectorAll('.startup-error-card button')].some((node) => node.innerText.includes('Повторить')),
    legacy: document.querySelector('.startup-error-card a')?.getAttribute('href') === '/admin'
  })`)
  await screenshot(cdp, 'startup-500.png')
  interceptedResponses.clear()
  if (!state.retry || !state.legacy) throw new Error(`Startup recovery actions are missing: ${JSON.stringify(state)}`)
  return state
}

async function inspectApiFailures(cdp) {
  console.error('[qa] 403/422 API failure states')
  const results = []
  for (const [status, detail] of [
    [403, 'Permission required: company.read'],
    [422, 'Invalid query parameters'],
  ]) {
    interceptedResponses.set('/api/companies', jsonResponse(status, detail))
    // Distinct query keys force a real refetch instead of reusing the cached
    // successful response from the previous page snapshot.
    const page = status === 403 ? 1 : 2
    await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2/companies?page=${page}` })
    await waitUntil(
      cdp,
      `document.querySelector('.page-state.state-error')?.innerText.includes(${JSON.stringify(detail)}) === true`,
      `${status} error state`,
    )
    results.push({ status, message: await evaluate(cdp, `document.querySelector('.page-state.state-error')?.innerText || ''`) })
    interceptedResponses.clear()
  }
  await screenshot(cdp, 'api-422.png')
  return results
}

async function inspectUnauthorizedRedirect(cdp) {
  console.error('[qa] 401 redirect')
  interceptedResponses.set('/api/admin-v2/bootstrap', jsonResponse(401, 'Session expired'))
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2/companies` })
  await waitUntil(
    cdp,
    `location.pathname === '/admin/login' && location.search.includes('next=')`,
    '401 login redirect',
  )
  const redirect = await evaluate(cdp, `location.pathname + location.search`)
  await screenshot(cdp, 'unauthorized-redirect.png')
  interceptedResponses.clear()

  // Restore the live session for any later assertions.
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2` })
  await waitForApp(cdp, 'Панель управления')
  return { redirect }
}

let chrome
let profileDir
let socket

try {
  await authenticate()
  const fixture = await ensureQaFixture()
  await mkdir(outputDir, { recursive: true })
  profileDir = await mkdtemp(path.join(tmpdir(), 'arv-admin-v2-'))
  chrome = spawn(chromePath, [
    '--headless=new',
    `--remote-debugging-port=${debugPort}`,
    '--remote-allow-origins=*',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    `--user-data-dir=${profileDir}`,
    'about:blank',
  ], { stdio: 'ignore', windowsHide: true })
  await waitForChrome()

  const targetResponse = await fetch(
    `http://127.0.0.1:${debugPort}/json/new?${encodeURIComponent('about:blank')}`,
    { method: 'PUT' },
  )
  const target = await targetResponse.json()
  socket = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true })
    socket.addEventListener('error', reject, { once: true })
  })

  const cdp = new CdpClient(socket)
  const browserErrors = []
  const networkRequests = []
  cdp.on('Network.requestWillBeSent', (params) => networkRequests.push(params.request.url))
  cdp.on('Runtime.exceptionThrown', (params) => browserErrors.push(params.exceptionDetails.text || 'Runtime exception'))
  cdp.on('Runtime.consoleAPICalled', (params) => {
    if (params.type === 'error') browserErrors.push(params.args.map((item) => item.value || item.description).join(' '))
  })
  cdp.on('Network.responseReceived', (params) => {
    if (params.response.status >= 400) browserErrors.push(`${params.response.status} ${params.response.url}`)
  })

  await cdp.send('Page.enable')
  await cdp.send('Runtime.enable')
  await cdp.send('Network.enable')
  await cdp.send('DOM.enable')
  cdp.on('Fetch.requestPaused', async (params) => {
    const match = [...interceptedResponses.entries()]
      .find(([fragment]) => params.request.url.includes(fragment))
    if (match) {
      const response = match[1]
      await cdp.send('Fetch.fulfillRequest', {
        requestId: params.requestId,
        responseCode: response.status,
        responseHeaders: response.headers,
        body: response.body,
      })
      return
    }
    await cdp.send('Fetch.continueRequest', { requestId: params.requestId })
  })
  await cdp.send('Fetch.enable', {
    patterns: [
      { urlPattern: '*/api/admin-v2/bootstrap*', requestStage: 'Request' },
      { urlPattern: '*/api/companies*', requestStage: 'Request' },
    ],
  })
  await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `
      localStorage.setItem('admin-v2-theme', 'light');
      window.__qaErrors = [];
      window.addEventListener('error', (event) => window.__qaErrors.push(event.message || String(event.error)));
      window.addEventListener('unhandledrejection', (event) => window.__qaErrors.push(String(event.reason?.stack || event.reason)));
    `,
  })
  for (const [name, value] of cookies) {
    await cdp.send('Network.setCookie', { name, value, url: baseUrl, path: '/' })
  }

  const results = []
  results.push(await inspectPage(cdp, {
    route: '/admin-v2', expectedText: 'Панель управления', screenshot: 'dashboard-desktop.png',
    width: 1440, height: 1000, mobile: false,
  }))
  results.push(await inspectPage(cdp, {
    route: '/admin-v2/content', expectedText: 'AR-контент', screenshot: 'content-desktop.png',
    width: 1440, height: 1000, mobile: false,
  }))
  results.push(await inspectPage(cdp, {
    route: '/admin-v2', expectedText: 'Панель управления', screenshot: 'dashboard-mobile.png',
    width: 390, height: 844, mobile: true,
  }))
  results.push(await inspectPage(cdp, {
    route: '/admin-v2/content', expectedText: 'AR-контент', screenshot: 'content-mobile.png',
    width: 390, height: 844, mobile: true,
  }))
  for (const [route, expectedText, screenshot] of [
    ['/admin-v2/companies', 'Компании', 'companies-desktop.png'],
    ['/admin-v2/projects', 'Проекты', 'projects-desktop.png'],
    ['/admin-v2/analytics', 'Аналитика', 'analytics-desktop.png'],
    ['/admin-v2/videos', 'Видеотека', 'videos-desktop.png'],
    ['/admin-v2/calendar', 'Календарь историй', 'calendar-desktop.png'],
    ['/admin-v2/backups', 'Резервные копии', 'backups-desktop.png'],
    ['/admin-v2/settings', 'Настройки', 'settings-desktop.png'],
    ['/admin-v2/notifications', 'Уведомления', 'notifications-desktop.png'],
  ]) {
    results.push(await inspectPage(cdp, {
      route, expectedText, screenshot, width: 1440, height: 1000, mobile: false,
    }))
  }

  await inspectMobileMenu(cdp)
  const interactions = await inspectInteractions(cdp)
  const analytics = await inspectAnalytics(cdp, networkRequests)
  const arDetail = await inspectArDetail(cdp, browserErrors, fixture)

  const relevantErrors = [...new Set(browserErrors)].filter((message) => !message.includes('favicon.ico'))
  if (relevantErrors.length) throw new Error(`Browser errors:\n${relevantErrors.join('\n')}`)
  const offline = await inspectOfflineBanner(cdp)
  const startupFailure = await inspectStartupFailure(cdp)
  const apiFailures = await inspectApiFailures(cdp)
  const unauthorized = await inspectUnauthorizedRedirect(cdp)
  console.log(JSON.stringify({ ok: true, outputDir, pages: results, interactions, analytics, arDetail, offline, startupFailure, apiFailures, unauthorized }, null, 2))
} finally {
  if (socket?.readyState === WebSocket.OPEN) socket.close()
  if (chrome && chrome.exitCode === null) {
    chrome.kill()
    await Promise.race([
      new Promise((resolve) => chrome.once('exit', resolve)),
      new Promise((resolve) => setTimeout(resolve, 2_000)),
    ])
  }
  if (profileDir) {
    for (let attempt = 0; attempt < 5; attempt += 1) {
      try {
        await rm(profileDir, { recursive: true, force: true })
        break
      } catch (error) {
        if (attempt === 4) throw error
        await new Promise((resolve) => setTimeout(resolve, 200))
      }
    }
  }
}
