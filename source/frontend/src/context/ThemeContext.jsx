import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const ThemeContext = createContext()
const themes = ['light', 'dark', 'neon']

const ThemeProvider = ({ children }) => {
  const [theme, setTheme] = useState(() => localStorage.getItem('sgp-theme') || 'dark')

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('sgp-theme', theme)
  }, [theme])

  const rotateTheme = useCallback(() => {
    setTheme((prev) => {
      const index = themes.indexOf(prev)
      return themes[(index + 1) % themes.length]
    })
  }, [])

  const value = useMemo(
    () => ({
      theme,
      setTheme,
      rotateTheme,
      themes
    }),
    [theme, rotateTheme]
  )

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

const useThemeContext = () => {
  const context = useContext(ThemeContext)
  if (!context) {
    throw new Error('useTheme must be used within ThemeProvider')
  }
  return context
}

export { ThemeProvider }
export default useThemeContext
