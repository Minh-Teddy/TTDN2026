/**
 * coreClient — Gateway gọi NGƯỢC về service webhook Python.
 *
 * 3 việc:
 *   - forwardInbound: đẩy tin khách vừa nhắn (đã chuẩn hoá) cho Python xử lý.
 *   - fetchActiveAccounts: khi khởi động, xin danh sách TK còn phiên + credential
 *     (đã giải mã) để nạp lại listener.
 *   - reportAccountStatus: báo Python khi 1 phiên chết / sống lại.
 *
 * Mọi request kèm header shared secret. Credential chỉ đi trong mạng nội bộ docker.
 */
import { config } from "./config.js";
import { logger } from "./logger.js";

export interface InboundMessage {
  account_id: string;
  thread_id: string;
  thread_type: number; // 0 = user, 1 = group
  message_id: string;
  text: string;
  sender_id: string;
  sender_name: string;
}

export interface ActiveAccount {
  account_id: string;
  bot_id: string;
  credential: unknown; // blob zca-js (cookie/imei/userAgent/...)
}

async function post(path: string, body: unknown): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), config.coreTimeoutMs);
  try {
    return await fetch(`${config.coreWebhookUrl}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Gateway-Secret": config.secret,
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

export async function forwardInbound(msg: InboundMessage): Promise<void> {
  try {
    const r = await post("/internal/zalo-user/inbound", msg);
    if (!r.ok) {
      logger.error("forwardInbound: Python trả lỗi", { status: r.status });
    }
  } catch (e) {
    logger.error("forwardInbound: không gọi được Python", { err: String(e) });
  }
}

export async function fetchActiveAccounts(): Promise<ActiveAccount[]> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), config.coreTimeoutMs);
  try {
    const r = await fetch(`${config.coreWebhookUrl}/internal/zalo-user/accounts`, {
      method: "GET",
      headers: { "X-Gateway-Secret": config.secret },
      signal: controller.signal,
    });
    if (!r.ok) {
      logger.error("fetchActiveAccounts: Python trả lỗi", { status: r.status });
      return [];
    }
    return (await r.json()) as ActiveAccount[];
  } catch (e) {
    logger.error("fetchActiveAccounts: không gọi được Python", { err: String(e) });
    return [];
  } finally {
    clearTimeout(timer);
  }
}

export async function reportAccountStatus(accountId: string, status: string): Promise<void> {
  try {
    await post("/internal/zalo-user/account-status", { account_id: accountId, status });
  } catch (e) {
    logger.error("reportAccountStatus: không gọi được Python", { err: String(e) });
  }
}
