import { useSyncExternalStore } from 'react'

/* Light or dark for the whole app, dark until someone switches: the class on <html>, which index.html sets before the first paint. */

const KEY = 'ht-mode'
const root = document.documentElement

/* Dark unless a stored choice says light. The leadership kiosk follows the same choice as every other page. */
const apply = () => {
  const dark = localStorage.getItem(KEY) !== 'light'
  root.classList.toggle('dark-mode-theme', dark)
}
addEventListener('storage', (e) => e.key === KEY && apply())

export const setDark = (dark: boolean) => { localStorage.setItem(KEY, dark ? 'dark' : 'light'); apply() }

const isDark = () => root.classList.contains('dark-mode-theme')
const watch = (changed: () => void) => {
  const seen = new MutationObserver(changed)
  seen.observe(root, { attributeFilter: ['class'] })
  return () => seen.disconnect()
}
export const useDark = () => useSyncExternalStore(watch, isDark)

/* Phone and portrait tablet: the shell becomes a top bar and a drawer. Live maps use this to show names instead of cards. */
const narrowQuery = () => matchMedia('(max-width: 900px)')
const watchNarrow = (changed: () => void) => {
  const query = narrowQuery()
  query.addEventListener('change', changed)
  return () => query.removeEventListener('change', changed)
}
export const useNarrow = () => useSyncExternalStore(watchNarrow, () => narrowQuery().matches)

export const toggleDark = () => setDark(localStorage.getItem(KEY) === 'light')
