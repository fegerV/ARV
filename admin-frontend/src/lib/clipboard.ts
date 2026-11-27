import { toast } from '@/composables/useFeedback'

/** Copy a value to the clipboard with a user-visible confirmation. */
export async function copyText(value: string | null | undefined, message = 'Скопировано'): Promise<void> {
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    toast.success(message)
  } catch {
    toast.error('Не удалось скопировать')
  }
}

/** Turn an arbitrary link into an absolute URL for copying/opening. */
export function absoluteUrl(value: string | null | undefined): string {
  if (!value) return ''
  try {
    return new URL(value, window.location.origin).href
  } catch {
    return value
  }
}
