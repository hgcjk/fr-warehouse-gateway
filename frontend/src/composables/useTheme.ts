import { computed, ref } from 'vue'

export type ThemeMode = 'light' | 'dark'

const STORAGE_KEY = 'ow-theme'

function readStored(): ThemeMode | null {
  try {
    const value = localStorage.getItem(STORAGE_KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null
  }
}

function systemPrefersDark(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches
}

function apply(mode: ThemeMode): void {
  document.documentElement.classList.toggle('dark', mode === 'dark')
}

// Module-level state so every component shares one theme.
const mode = ref<ThemeMode>(readStored() ?? (systemPrefersDark() ? 'dark' : 'light'))

/** Apply the saved (or system) theme before the app mounts to avoid a light flash. */
export function initTheme(): void {
  apply(mode.value)
  // Follow the system setting until the user picks a theme explicitly.
  window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
    if (readStored() === null) {
      mode.value = event.matches ? 'dark' : 'light'
      apply(mode.value)
    }
  })
}

export function useTheme() {
  const isDark = computed(() => mode.value === 'dark')

  function setTheme(next: ThemeMode): void {
    mode.value = next
    apply(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // Storage may be unavailable (private mode); the theme still applies for this visit.
    }
  }

  function toggle(): void {
    setTheme(isDark.value ? 'light' : 'dark')
  }

  return { mode, isDark, setTheme, toggle }
}
