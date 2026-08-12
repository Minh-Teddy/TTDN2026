import { theme, type ThemeConfig } from "antd";
import { palette, semantic, fontStack } from "./tokens";

// ===== Thương hiệu — CHỈNH Ở ĐÂY khi có asset (logo/màu/font) =====
// Khi có logo: bỏ comment logoUrl và Topbar sẽ render <img> thay cho emoji.
export const BRAND = {
  name: "Minh AI",
  shortName: "Minh AI",
  subtitle: "Omnichannel Intelligence",
  logoEmoji: "✦",
  logoUrl: "" as string, // ví dụ: "/logo.svg" (đặt file trong admin-web/public/)
};

export type ThemeMode = "light" | "dark";
/** Vai trò xác định accent: khách hàng = Blue, quản trị = Indigo. */
export type ThemeRole = "customer" | "admin";

const brandTokens: ThemeConfig["token"] = {
  // colorPrimary/colorInfo đặt theo role trong createThemeConfig().
  colorSuccess: semantic.success,
  colorWarning: semantic.warning,
  colorError: semantic.error,
  borderRadius: 11,
  borderRadiusLG: 18,
  borderRadiusSM: 8,
  fontSize: 15,
  controlHeight: 40,
  controlHeightLG: 46,
  controlHeightSM: 32,
  fontFamily: fontStack,
};

export function createThemeConfig(
  mode: ThemeMode,
  role: ThemeRole = "customer",
): ThemeConfig {
  const isDark = mode === "dark";
  const admin = role === "admin";
  // Accent theo vai trò: khách hàng = Blue, quản trị = Indigo.
  const accent = {
    base: admin ? palette.indigo[600] : palette.blue[600],
    border: admin ? "#818cf8" : "#60a5fa",
    hoverBorder: admin ? "#a5b4fc" : palette.blue[300],
    shadowRgb: admin ? "79, 70, 229" : "37, 99, 235",
    softLight: admin ? palette.indigo[50] : palette.blue[50],
    softDark: admin ? "rgba(79,70,229,.18)" : "rgba(37,99,235,.18)",
  };
  return {
    algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
    token: {
      ...brandTokens,
      colorPrimary: accent.base,
      colorInfo: accent.base,
      colorBgLayout: isDark ? "#090e16" : "#f5f7fb",
      colorBgContainer: isDark ? "#121923" : "#ffffff",
      colorBorder: isDark ? "#2a3544" : "#e6ebf2",
      colorBorderSecondary: isDark ? "#232d3a" : "#edf1f6",
      colorText: isDark ? "rgba(255,255,255,.9)" : "#172033",
      colorTextSecondary: isDark ? "rgba(255,255,255,.56)" : "#64748b",
      boxShadow: isDark
        ? "0 1px 2px rgba(0,0,0,.24), 0 12px 32px rgba(0,0,0,.2)"
        : "0 1px 2px rgba(15,23,42,.04), 0 10px 30px rgba(15,23,42,.07)",
      boxShadowSecondary: isDark
        ? "0 6px 20px rgba(0,0,0,.16)"
        : "0 1px 2px rgba(15,23,42,.03), 0 6px 18px rgba(15,23,42,.05)",
    },
    components: {
      Button: {
        fontWeight: 600,
        borderRadius: 9,
        defaultBorderColor: isDark ? "#3a4352" : "#dce3ec",
        defaultColor: isDark ? "rgba(255,255,255,.88)" : "#334155",
        defaultShadow: isDark
          ? "0 1px 2px rgba(0,0,0,.24)"
          : "0 1px 2px rgba(15,23,42,.05)",
        primaryShadow: `0 ${isDark ? 7 : 8}px ${
          isDark ? 16 : 18
        }px rgba(${accent.shadowRgb},.2)`,
      },
      Card: {
        bodyPadding: 22,
        headerBg: "transparent",
      },
      Table: {
        cellFontSize: 14,
        cellPaddingBlock: 14,
        cellPaddingInline: 16,
        headerBg: isDark ? "#1b2230" : "#f7f9fc",
        headerColor: isDark ? "rgba(255,255,255,.62)" : "#64748b",
        rowHoverBg: isDark ? "#192130" : "#f8fbff",
        borderColor: isDark ? "#2b3442" : "#edf1f6",
      },
      Tag: {
        fontSizeSM: 13,
        borderRadiusSM: 999,
      },
      Input: {
        activeBorderColor: accent.border,
        hoverBorderColor: accent.hoverBorder,
        activeShadow: `0 0 0 3px rgba(${accent.shadowRgb}, 0.1)`,
      },
      Select: {
        activeBorderColor: accent.border,
        hoverBorderColor: accent.hoverBorder,
        activeOutlineColor: `rgba(${accent.shadowRgb}, 0.1)`,
      },
      Pagination: {
        itemActiveBg: isDark ? accent.softDark : accent.softLight,
        itemBg: "transparent",
      },
    },
  };
}

export const themeConfig = createThemeConfig("light");
