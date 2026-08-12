import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ConfigProvider } from "antd";
import viVN from "antd/locale/vi_VN";
import { createThemeConfig, type ThemeMode } from "./theme";
import { useAuth } from "./auth/AuthContext";

const STORAGE_KEY = "admin-theme-mode";

interface ThemeModeContextValue {
  mode: ThemeMode;
  toggleMode: () => void;
  setMode: (mode: ThemeMode) => void;
  /** Đổi giao diện tạm thời mà không ghi đè lựa chọn đã lưu (vd: ép sáng ở màn đăng nhập). */
  setTransientMode: (mode: ThemeMode) => void;
  /** Khôi phục giao diện về lựa chọn đã lưu trong localStorage. */
  restoreStoredMode: () => void;
}

const ThemeModeContext = createContext<ThemeModeContextValue | null>(null);

function readStoredMode(): ThemeMode {
  const stored = localStorage.getItem(STORAGE_KEY);
  return stored === "dark" ? "dark" : "light";
}

export function ThemeModeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(readStoredMode);

  const setMode = (next: ThemeMode) => {
    setModeState(next);
    localStorage.setItem(STORAGE_KEY, next);
  };

  const value = useMemo<ThemeModeContextValue>(
    () => ({
      mode,
      setMode,
      toggleMode: () => setMode(mode === "dark" ? "light" : "dark"),
      setTransientMode: (next: ThemeMode) => setModeState(next),
      restoreStoredMode: () => setModeState(readStoredMode()),
    }),
    [mode],
  );

  useEffect(() => {
    document.documentElement.dataset.theme = mode;
  }, [mode]);

  return (
    <ThemeModeContext.Provider value={value}>
      {children}
    </ThemeModeContext.Provider>
  );
}

/**
 * Áp theme AntD theo cả giao diện (sáng/tối) lẫn vai trò (khách hàng = Blue,
 * quản trị = Indigo). Phải đặt BÊN TRONG ThemeModeProvider và AuthProvider.
 */
export function ThemedConfigProvider({ children }: { children: ReactNode }) {
  const { mode } = useThemeMode();
  const { isAdmin } = useAuth();
  const role = isAdmin ? "admin" : "customer";

  useEffect(() => {
    document.documentElement.dataset.role = role;
  }, [role]);

  return (
    <ConfigProvider locale={viVN} theme={createThemeConfig(mode, role)}>
      {children}
    </ConfigProvider>
  );
}

export function useThemeMode() {
  const ctx = useContext(ThemeModeContext);
  if (!ctx) throw new Error("useThemeMode must be used inside ThemeModeProvider");
  return ctx;
}
