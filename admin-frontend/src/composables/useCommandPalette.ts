import { reactive } from 'vue'

export const commandState = reactive({ open: false })

export function openCommand(): void {
  commandState.open = true
}

export function closeCommand(): void {
  commandState.open = false
}

export function toggleCommand(): void {
  commandState.open = !commandState.open
}
