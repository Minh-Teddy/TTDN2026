/**
 * Cấu hình Gateway — đọc từ biến môi trường (xem .env.example).
 */

function required(name: string, fallback?: string): string {
  const v = process.env[name] ?? fallback;
  if (v === undefined || v === "") {
    throw new Error(`Thiếu biến môi trường bắt buộc: ${name}`);
  }
  return v;
}

export const config = {
  port: parseInt(process.env.GATEWAY_PORT ?? "8090", 10),
  // Shared secret xác thực Gateway <-> Python (bắt buộc).
  secret: required("GATEWAY_SECRET"),
  // URL webhook Python để forward tin / nạp phiên / báo trạng thái.
  coreWebhookUrl: (process.env.CORE_WEBHOOK_URL ?? "http://webhook:8001").replace(/\/$/, ""),
  coreTimeoutMs: parseInt(process.env.CORE_TIMEOUT_MS ?? "30000", 10),
  zaloLanguage: process.env.ZALO_LANGUAGE ?? "VI",
  logLevel: process.env.LOG_LEVEL ?? "info",
} as const;
