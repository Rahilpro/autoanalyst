"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useSyncExternalStore } from "react";

type Theme = "light" | "dark";
const ThemeContext = createContext<{ theme: Theme; toggleTheme: () => void }>({ theme: "light", toggleTheme: () => {} });

function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener("autoanalyst-theme-change", callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener("autoanalyst-theme-change", callback);
  };
}
function getThemeSnapshot(): Theme {
  return window.localStorage.getItem("autoanalyst-theme") === "dark" ? "dark" : "light";
}
function getServerThemeSnapshot(): Theme { return "light"; }

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const theme = useSyncExternalStore(subscribe, getThemeSnapshot, getServerThemeSnapshot);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggleTheme = useCallback(() => {
    const next = getThemeSnapshot() === "light" ? "dark" : "light";
    window.localStorage.setItem("autoanalyst-theme", next);
    document.documentElement.dataset.theme = next;
    window.dispatchEvent(new Event("autoanalyst-theme-change"));
  }, []);
  const value = useMemo(() => ({ theme, toggleTheme }), [theme, toggleTheme]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() { return useContext(ThemeContext); }
