import { ref, computed, watch } from 'vue'

const STORAGE_KEY = 'app-theme'

// localStorage / matchMedia can be missing or throw (SSR, privacy modes, old browsers),
// so every access is guarded and falls back to light.
const readStoredTheme = () => {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (stored === 'light' || stored === 'dark') return stored
  } catch (e) {
    // ignore: storage unavailable
  }
  return null
}

const systemPrefersDark = () => {
  try {
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches)
  } catch (e) {
    return false
  }
}

const applyTheme = (value) => {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = value
  }
}

const theme = ref(readStoredTheme() || (systemPrefersDark() ? 'dark' : 'light'))

// Applied at module load (imported from main.js before mount) so the first paint
// already uses the right palette and does not flash the light theme.
applyTheme(theme.value)

watch(theme, (value) => {
  applyTheme(value)
  try {
    window.localStorage.setItem(STORAGE_KEY, value)
  } catch (e) {
    // ignore: storage unavailable
  }
})

const isDark = computed(() => theme.value === 'dark')

export function useTheme() {
  const toggleTheme = () => {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
  }

  return { theme, isDark, toggleTheme }
}
