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

const prefersReducedMotion = (): boolean =>
  window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

let transitionTimer: ReturnType<typeof setTimeout> | undefined

/**
 * Switch themes with a short cross-fade. Browsers with the View Transitions API
 * fade the whole page; others get a brief colour transition on every element.
 */
function applyWithTransition(mode: ThemeMode): void {
  if (prefersReducedMotion()) {
    apply(mode)
    return
  }
  const doc = document as Document & { startViewTransition?: (update: () => void) => unknown }
  if (typeof doc.startViewTransition === 'function') {
    doc.startViewTransition(() => apply(mode))
    return
  }
  const root = document.documentElement
  root.classList.add('theme-transition')
  apply(mode)
  clearTimeout(transitionTimer)
  transitionTimer = setTimeout(() => root.classList.remove('theme-transition'), 400)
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
    applyWithTransition(next)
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
