import { reactive, ref } from 'vue'

export type ToastKind = 'success' | 'error' | 'info'

export interface Toast {
  id: number
  kind: ToastKind
  text: string
}

export const toasts = ref<Toast[]>([])
let nextToastId = 0

function dismiss(id: number) {
  const index = toasts.value.findIndex((item) => item.id === id)
  if (index >= 0) toasts.value.splice(index, 1)
}

export function notify(kind: ToastKind, text: string): void {
  const id = ++nextToastId
  toasts.value.push({ id, kind, text })
  window.setTimeout(() => dismiss(id), kind === 'error' ? 6000 : 3500)
}

export const toast = {
  success: (text: string) => notify('success', text),
  error: (text: string) => notify('error', text),
  info: (text: string) => notify('info', text),
}

export interface ConfirmOptions {
  title: string
  message: string
  confirmLabel?: string
  danger?: boolean
}

interface ConfirmState extends ConfirmOptions {
  open: boolean
  confirmLabel: string
  danger: boolean
  pending: boolean
  resolve: ((value: boolean) => void) | null
}

export const confirmState = reactive<ConfirmState>({
  open: false,
  title: '',
  message: '',
  confirmLabel: 'Подтвердить',
  danger: true,
  pending: false,
  resolve: null,
})

/** Promise-based replacement for window.confirm, shared by every view. */
export function confirm(options: ConfirmOptions): Promise<boolean> {
  confirmState.resolve?.(false)
  confirmState.open = true
  confirmState.title = options.title
  confirmState.message = options.message
  confirmState.confirmLabel = options.confirmLabel || 'Подтвердить'
  confirmState.danger = options.danger !== false
  confirmState.pending = false
  return new Promise<boolean>((resolve) => {
    confirmState.resolve = resolve
  })
}

export function settleConfirm(value: boolean) {
  const resolve = confirmState.resolve
  confirmState.resolve = null
  confirmState.open = false
  resolve?.(value)
}
