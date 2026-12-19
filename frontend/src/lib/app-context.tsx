"use client";

import React, { createContext, useContext, useEffect, useState } from "react";

export type ThemeMode = "light" | "dark";

interface AppContextValue {
  theme: ThemeMode;
  toggleTheme: () => void;
  demoOnly: boolean;
}

const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "true";

const AppContext = createContext<AppContextValue>({
  theme: "light",
  toggleTheme: () => {},
  demoOnly: DEMO_ONLY,
});

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<ThemeMode>("light");

  useEffect(() => {
    const saved = localStorage.getItem("modelbench_theme");
    const initial: ThemeMode = saved === "dark" ? "dark" : "light";
    setTheme(initial);
    document.documentElement.setAttribute("data-theme", initial);
  }, []);

  const toggleTheme = () => {
    const next: ThemeMode = theme === "light" ? "dark" : "light";
    setTheme(next);
    localStorage.setItem("modelbench_theme", next);
    document.documentElement.setAttribute("data-theme", next);
  };

  return (
    <AppContext.Provider value={{ theme, toggleTheme, demoOnly: DEMO_ONLY }}>
      {children}
    </AppContext.Provider>
  );
}

export function useAppContext() {
  return useContext(AppContext);
}
