import { afterEach, describe, expect, it, vi } from 'vitest'

import { errorMessage, networkErrorMessage, query, upload } from './api'

afterEach(() => vi.unstubAllGlobals())

describe('query', () => {
  it('keeps valid filters and omits empty values', () => {
    expect(query({ page: 2, search: 'Иван', status: '', active: false, missing: null }))
      .toBe('?page=2&search=%D0%98%D0%B2%D0%B0%D0%BD&active=false')
  })

  it('returns an empty suffix when no parameters are set', () => {
    expect(query({ search: '', page: undefined })).toBe('')
  })
})

describe('API failure messages', () => {
  it('formats FastAPI validation errors for the form', () => {
    expect(errorMessage({ detail: [{ msg: 'Field required' }, { msg: 'Invalid email' }] }, 'Ошибка'))
      .toBe('Field required; Invalid email')
  })

  it('keeps backend authorization details and handles offline mode', () => {
    expect(errorMessage({ detail: 'Permission required: content.manage' }, 'Forbidden'))
      .toBe('Permission required: content.manage')
    expect(networkErrorMessage(false)).toBe('Нет подключения к интернету.')
    expect(networkErrorMessage(true)).toBe('Сервер не отвечает. Повторите попытку.')
  })

  it('bounds uploads and reports a timeout', async () => {
    let created: FakeXhr | undefined

    class FakeXhr {
      timeout = 0
      status = 0
      statusText = ''
      responseText = ''
      withCredentials = false
      listeners = new Map<string, () => void>()
      upload = { addEventListener: vi.fn() }

      constructor() { created = this }
      open() {}
      setRequestHeader() {}
      addEventListener(type: string, callback: () => void) { this.listeners.set(type, callback) }
      send() { queueMicrotask(() => this.listeners.get('timeout')?.()) }
    }

    vi.stubGlobal('document', { cookie: '' })
    vi.stubGlobal('XMLHttpRequest', FakeXhr)

    await expect(upload('/api/upload', 'POST', new FormData(), () => {}, 25))
      .rejects.toMatchObject({ status: 0 })
    expect(created?.timeout).toBe(25)
  })
})
