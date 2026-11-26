import { spawn } from 'node:child_process'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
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

async function waitForApp(cdp, expectedText, attemptsTotal = 80) {
  for (let attempt = 0; attempt < attemptsTotal; attempt += 1) {
    const result = await cdp.send('Runtime.evaluate', {
      expression: `document.querySelector('main h1')?.innerText.includes(${JSON.stringify(expectedText)}) === true`,
      returnByValue: true,
    })
    if (result.result.value === true) return
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Page did not render expected text: ${expectedText}`)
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

async function waitUntil(cdp, expression, label, attempts = 80) {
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
    top: document.querySelectorAll('.top-content-grid > a').length,
    csv: [...document.querySelectorAll('button')].some((node) => node.innerText.includes('Экспорт CSV'))
  })`)
  if (
    rendered.stats !== 4 || !rendered.chart || rendered.secondary !== 2
    || rendered.companies < 1 || rendered.top < 1 || !rendered.csv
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
  if (!payload.browsers.length || !payload.device_models.length || !payload.companies.length) {
    throw new Error(`Analytics breakdowns are empty: ${JSON.stringify(payload)}`)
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

async function inspectArDetail(cdp, browserErrors) {
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await cdp.send('Page.navigate', { url: `${baseUrl}/admin-v2/content/1` })
  try {
    await waitForApp(cdp, 'AR-2026-0042', 120)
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
  await setNativeInput(cdp, '.playback-bar select', 'manual')
  await waitForToast(cdp, 'Режим воспроизведения обновлён')
  await waitForDetailIdle(cdp)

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
  await waitUntil(cdp, `document.querySelectorAll('.calendar-day').length > 0`, 'rotation calendar')
  await screenshot(cdp, 'ar-detail-rotation.png')
  await setNativeInput(cdp, '.rotation-form input[type="number"]', '3', 'HTMLInputElement', 'input')
  await evaluate(cdp, `[...document.querySelectorAll('button')].find((node) => node.innerText.includes('Сохранить ротацию'))?.click()`)
  await waitForToast(cdp, 'Ротация сохранена')
  await waitForDetailIdle(cdp)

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
    marker: true,
    photoUpload: true,
    mobile: true,
  }
}

async function inspectMobileMenu(cdp) {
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

let chrome
let profileDir
let socket

try {
  await authenticate()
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
  await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
    source: `localStorage.setItem('admin-v2-theme', 'light')`,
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
  const arDetail = await inspectArDetail(cdp, browserErrors)

  const relevantErrors = [...new Set(browserErrors)].filter((message) => !message.includes('favicon.ico'))
  if (relevantErrors.length) throw new Error(`Browser errors:\n${relevantErrors.join('\n')}`)
  console.log(JSON.stringify({ ok: true, outputDir, pages: results, interactions, analytics, arDetail }, null, 2))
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
