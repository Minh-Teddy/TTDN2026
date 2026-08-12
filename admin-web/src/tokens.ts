// ============================================================================
// DESIGN TOKENS — NGUỒN SỰ THẬT (TypeScript)
// ----------------------------------------------------------------------------
// - theme.ts (AntD ConfigProvider) đọc màu/font từ đây.
// - tokens.css PHẢN CHIẾU các giá trị màu này cho CSS thuần (giữ ĐỒNG BỘ tay).
//   Khi đổi 1 màu: sửa ở ĐÂY và sửa biến tương ứng trong tokens.css.
// - Quy ước: KHÔNG hardcode hex/px trong component nữa — dùng token (TS) hoặc
//   biến CSS (var(--color-*), var(--space-*)…).
// ============================================================================

/** Bảng màu có ramp đầy đủ. */
export const palette = {
  // Neutral — Slate (xương sống: nền/viền/chữ)
  slate: {
    50: "#f8fafc",
    100: "#f1f5f9",
    200: "#e2e8f0",
    300: "#cbd5e1",
    400: "#94a3b8",
    500: "#64748b",
    600: "#475569",
    700: "#334155",
    800: "#1e293b",
    900: "#0f172a",
  },
  // Primary — Blue (giữ tông xanh hiện tại #2563eb)
  blue: {
    50: "#eff6ff",
    100: "#dbeafe",
    300: "#93c5fd",
    500: "#3b82f6",
    600: "#2563eb",
    700: "#1d4ed8",
  },
  // Admin accent — Indigo (khu vực quản trị, kích hoạt ở P1)
  indigo: {
    50: "#eef2ff",
    600: "#4f46e5",
    700: "#4338ca",
  },
  white: "#ffffff",
  black: "#000000",
} as const;

/** Vai trò màu ngữ nghĩa (semantic). */
export const semantic = {
  primary: palette.blue[600], // #2563eb
  info: palette.blue[600],
  success: "#16a34a",
  warning: "#d97706",
  error: "#dc2626",
} as const;

/** Accent riêng cho khu vực quản trị (admin) — dùng ở P1. */
export const adminAccent = palette.indigo[600]; // #4f46e5

/** Thang khoảng cách (lưới 4px). */
export const space = {
  1: 4,
  2: 8,
  3: 12,
  4: 16,
  5: 20,
  6: 24,
  8: 32,
  10: 40,
  12: 48,
  16: 64,
} as const;

/** Bo góc. */
export const radius = { sm: 8, md: 10, lg: 14, pill: 999 } as const;

/** Type scale (size px / line-height px / weight). base = 15 theo yêu cầu. */
export const text = {
  xs: { size: 12, line: 16, weight: 500 },
  sm: { size: 13, line: 20, weight: 400 },
  base: { size: 15, line: 24, weight: 400 },
  md: { size: 16, line: 24, weight: 600 }, // H3
  lg: { size: 20, line: 28, weight: 600 }, // H2
  xl: { size: 24, line: 32, weight: 700 }, // H1
  "2xl": { size: 30, line: 38, weight: 700 }, // Display
} as const;

/** Font stack (Inter self-host + fallback hệ thống). */
export const fontStack =
  '"Inter Variable", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';

/** Đổ bóng (3 mức). */
export const shadow = {
  sm: "0 1px 2px rgba(15,23,42,.06)",
  md: "0 4px 12px rgba(15,23,42,.08)",
  lg: "0 12px 32px rgba(15,23,42,.10)",
} as const;
