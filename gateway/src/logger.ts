/**
 * Logger tối giản — in JSON-ish 1 dòng, đủ để đọc log docker. KHÔNG log credential.
 */
import { config } from "./config.js";

const LEVELS: Record<string, number> = { debug: 10, info: 20, warn: 30, error: 40 };
const threshold = LEVELS[config.logLevel] ?? 20;

function emit(level: string, msg: string, extra?: unknown): void {
  if ((LEVELS[level] ?? 20) < threshold) return;
  const ts = new Date().toISOString();
  const tail = extra === undefined ? "" : " " + safeStringify(extra);
  const line = `${ts} ${level.toUpperCase()} ${msg}${tail}`;
  if (level === "error" || level === "warn") console.error(line);
  else console.log(line);
}

function safeStringify(v: unknown): string {
  try {
    return typeof v === "string" ? v : JSON.stringify(v);
  } catch {
    return String(v);
  }
}

export const logger = {
  debug: (msg: string, extra?: unknown) => emit("debug", msg, extra),
  info: (msg: string, extra?: unknown) => emit("info", msg, extra),
  warn: (msg: string, extra?: unknown) => emit("warn", msg, extra),
  error: (msg: string, extra?: unknown) => emit("error", msg, extra),
};
