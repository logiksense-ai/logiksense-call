import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

/**
 * Colour theme.
 *
 * Three preferences — light, dark, or follow the operating system — resolved to
 * one applied theme. "System" is the default and keeps following the OS while
 * it is chosen, so a machine that switches to dark at sunset takes the app
 * with it.
 *
 * The preference is a per-browser convenience, so storage that is unavailable
 * (private windows, blocked site data) degrades to "system" rather than failing.
 */

const ThemeContext = createContext(null);

const STORAGE_KEY = 'app_theme';
export const THEME_PREFERENCES = ['light', 'dark', 'system'];
const DARK_QUERY = '(prefers-color-scheme: dark)';

function readPreference() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return THEME_PREFERENCES.includes(saved) ? saved : 'system';
  } catch {
    return 'system';
  }
}

function writePreference(value) {
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
  } catch {
    // Not persisted; the choice still applies for this visit.
  }
}

function systemPrefersDark() {
  return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches;
}

export function ThemeProvider({ children }) {
  const [preference, setPreferenceState] = useState(readPreference);
  const [systemDark, setSystemDark] = useState(systemPrefersDark);

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const query = window.matchMedia(DARK_QUERY);
    const onChange = () => setSystemDark(query.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  const isDark = preference === 'dark' || (preference === 'system' && systemDark);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', isDark);
  }, [isDark]);

  const setPreference = useCallback((value) => {
    if (!THEME_PREFERENCES.includes(value)) return;
    setPreferenceState(value);
    writePreference(value);
  }, []);

  const toggleTheme = useCallback(() => setPreference(isDark ? 'light' : 'dark'), [isDark, setPreference]);

  const value = useMemo(
    () => ({ preference, setPreference, isDark, toggleTheme }),
    [preference, setPreference, isDark, toggleTheme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const context = useContext(ThemeContext);
  if (!context) {
    throw new Error('useTheme must be used within ThemeProvider');
  }
  return context;
}
