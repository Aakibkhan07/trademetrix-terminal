'use client'

import { useEffect, useCallback } from 'react'

/**
 * The app is black only since the black, orange and gold redesign. The hook keeps its
 * shape so older callers still compile; the theme is always dark and toggling does
 * nothing. A saved light choice from before is cleared.
 */
export function useTheme() {
  const theme = 'dark' as 'dark' | 'light'

  useEffect(() => {
    localStorage.removeItem('tm_theme')
    document.documentElement.setAttribute('data-theme', 'dark')
  }, [])

  const setTheme = useCallback((_t: 'dark' | 'light') => {}, [])
  const toggleTheme = useCallback(() => {}, [])

  return { theme, setTheme, toggleTheme }
}
