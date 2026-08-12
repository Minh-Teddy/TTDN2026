/**
 * sessionManager — TRÁI TIM Gateway. Cô lập TOÀN BỘ lời gọi zca-js ở đây.
 *
 * ⚠️ PHỤ THUỘC PHIÊN BẢN: zca-js là thư viện non-official, API có thể đổi giữa các
 * bản. Nếu build/chạy lỗi ở tầng zca-js, chỉ cần sửa DUY NHẤT file này cho khớp
 * phiên bản đã cài (xem README). Các chỗ gọi zca-js đều đánh dấu [zca-js].
 *
 * Hai loại state:
 *   - loginSessions: phiên đăng nhập QR đang diễn ra (login_id -> tiến trình + QR).
 *   - liveSessions : phiên đã đăng nhập, đang giữ WebSocket (account_id -> api + bot).
 */
import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import * as zca from "zca-js";

import { config } from "./config.js";
import { logger } from "./logger.js";
import { forwardInbound, reportAccountStatus, type ActiveAccount } from "./coreClient.js";

// zca-js: type export ở entry gốc bị lỗi ("export * from ./dist" + "export as namespace")
// -> lấy qua namespace + any cho chắc; runtime vẫn có đủ Zalo + enum.
const ZaloCtor: any = (zca as any).Zalo;
const QRE: any = (zca as any).LoginQRCallbackEventType; // enum SỐ: QRCodeGenerated=0..GotLoginInfo=4

// zca-js không đảm bảo type ổn định giữa các bản -> dùng lỏng để build luôn xanh.
type ZaloApi = any;

export type LoginStatus =
  | "starting"
  | "qr_ready"
  | "scanned"
  | "success"
  | "failed"
  | "expired";

interface LoginSession {
  loginId: string;
  botId: string;
  status: LoginStatus;
  qrImage?: string; // base64 (không kèm tiền tố data:)
  error?: string;
  account?: { accountId: string; displayName: string | null };
  credential?: unknown; // blob để Python mã hoá & lưu
  createdAt: number;
}

interface LiveSession {
  api: ZaloApi;
  botId: string;
}

const loginSessions = new Map<string, LoginSession>();
const liveSessions = new Map<string, LiveSession>();

// ===== Đăng nhập QR =====

export function startLogin(botId: string): string {
  const loginId = randomId();
  const sess: LoginSession = {
    loginId,
    botId,
    status: "starting",
    createdAt: Date.now(),
  };
  loginSessions.set(loginId, sess);
  // Chạy nền — KHÔNG await; UI sẽ poll getLoginStatus.
  void runQrLogin(sess).catch((e) => {
    sess.status = "failed";
    sess.error = String(e);
    logger.error("runQrLogin thất bại", { loginId, err: String(e) });
  });
  return loginId;
}

async function runQrLogin(sess: LoginSession): Promise<void> {
  const zalo = new ZaloCtor();
  let captured: any = null;

  // [zca-js] loginQR(options, callback) -> resolve = API sau khi đăng nhập xong.
  // event.type là ENUM SỐ (LoginQRCallbackEventType). GotLoginInfo.data={cookie,imei,userAgent}.
  const api: ZaloApi = await zalo.loginQR(
    { language: config.zaloLanguage },
    (event: any) => {
      switch (event?.type) {
        case QRE.QRCodeGenerated:
          sess.qrImage = event?.data?.image ?? undefined; // base64 PNG
          sess.status = "qr_ready";
          logger.info("QR sẵn sàng", { loginId: sess.loginId });
          break;
        case QRE.QRCodeScanned:
          sess.status = "scanned";
          sess.account = { accountId: "", displayName: event?.data?.display_name ?? null };
          break;
        case QRE.QRCodeExpired:
          sess.status = "expired";
          break;
        case QRE.QRCodeDeclined:
          sess.status = "failed";
          sess.error = "declined";
          break;
        case QRE.GotLoginInfo:
          // {cookie, imei, userAgent} — Python lưu (mã hoá) + dùng để login lại sau.
          captured = event?.data ?? null;
          break;
      }
    },
  );

  // Lấy account_id (uid của chính TK) + credential + tên hiển thị.
  let ownId: any = await safeCall(() => api.getOwnId());
  if (!ownId) ownId = (await safeCall(() => api.getContext()))?.uid;
  const accountId = String(ownId ?? "");
  const credential = captured ?? (await safeCall(() => api.getContext()));
  let displayName = sess.account?.displayName ?? null;
  const info = await safeCall(() => api.fetchAccountInfo());
  if (info?.profile?.displayName) displayName = info.profile.displayName;

  if (!accountId) {
    sess.status = "failed";
    sess.error = "no_account_id";
    logger.error("Đăng nhập QR xong nhưng không lấy được account_id", { loginId: sess.loginId });
    return;
  }

  registerLiveSession(accountId, sess.botId, api);

  sess.account = { accountId, displayName };
  sess.credential = credential;
  sess.status = "success";
  logger.info("Đăng nhập QR thành công", { loginId: sess.loginId, accountId });
}

export function getLoginStatus(loginId: string): LoginSession | undefined {
  return loginSessions.get(loginId);
}

// Dọn phiên login QR cũ (quá 10 phút) để không rò bộ nhớ.
export function sweepLoginSessions(): void {
  const now = Date.now();
  for (const [id, s] of loginSessions) {
    if (now - s.createdAt > 10 * 60_000) loginSessions.delete(id);
  }
}

// ===== Phiên sống (WebSocket) =====

function registerLiveSession(accountId: string, botId: string, api: ZaloApi): void {
  // Nếu đã có phiên cũ cho account này -> dừng listener cũ.
  stopLiveSession(accountId);
  liveSessions.set(accountId, { api, botId });

  // [zca-js] listener: nhận tin realtime.
  try {
    api.listener.on("message", (message: any) => {
      void handleIncoming(accountId, message);
    });
    api.listener.on("error", (err: any) => {
      logger.warn("listener error", { accountId, err: String(err) });
    });
    api.listener.on("closed", () => {
      logger.warn("listener đóng — đánh dấu expired", { accountId });
      liveSessions.delete(accountId);
      void reportAccountStatus(accountId, "expired");
    });
    api.listener.start();
    logger.info("Đã mở listener", { accountId });
  } catch (e) {
    logger.error("Không mở được listener", { accountId, err: String(e) });
  }
}

async function handleIncoming(accountId: string, message: any): Promise<void> {
  try {
    // [zca-js] bỏ tin do CHÍNH mình gửi (loop guard).
    if (message?.isSelf) return;

    const data = message?.data ?? {};
    const content = data?.content;
    const text = typeof content === "string" ? content : content?.title ?? content?.text ?? "";
    if (!text) return; // tạm chỉ xử lý text (ảnh/sticker bỏ qua ở bản đầu).

    await forwardInbound({
      account_id: accountId,
      thread_id: String(message?.threadId ?? data?.idTo ?? data?.uidFrom ?? ""),
      thread_type: Number(message?.type ?? 0),
      message_id: String(data?.msgId ?? data?.cliMsgId ?? ""),
      text,
      sender_id: String(data?.uidFrom ?? ""),
      sender_name: String(data?.dName ?? ""),
    });
  } catch (e) {
    logger.error("handleIncoming lỗi", { accountId, err: String(e) });
  }
}

function stopLiveSession(accountId: string): void {
  const s = liveSessions.get(accountId);
  if (!s) return;
  try {
    s.api.listener?.stop?.();
  } catch {
    /* ignore */
  }
  liveSessions.delete(accountId);
}

export async function sendText(
  accountId: string,
  threadId: string,
  threadType: number,
  text: string,
): Promise<boolean> {
  const s = liveSessions.get(accountId);
  if (!s) {
    logger.warn("sendText: không có phiên sống", { accountId });
    return false;
  }
  try {
    // [zca-js] sendMessage({ msg }, threadId, threadType). threadType: 0=user, 1=group.
    await s.api.sendMessage({ msg: text }, threadId, threadType);
    return true;
  } catch (e) {
    logger.error("sendText lỗi", { accountId, err: String(e) });
    return false;
  }
}

export async function sendImage(
  accountId: string,
  threadId: string,
  threadType: number,
  imageUrl: string,
): Promise<boolean> {
  const s = liveSessions.get(accountId);
  if (!s) return false;
  let tmp: string | null = null;
  try {
    // zca-js gửi ảnh bằng ĐƯỜNG DẪN FILE cục bộ -> tải URL về temp trước.
    tmp = await downloadToTemp(imageUrl);
    // [zca-js] gửi kèm attachments là mảng path file.
    await s.api.sendMessage({ msg: "", attachments: [tmp] }, threadId, threadType);
    return true;
  } catch (e) {
    logger.error("sendImage lỗi", { accountId, url: imageUrl, err: String(e) });
    return false;
  } finally {
    if (tmp) fs.unlink(tmp).catch(() => undefined);
  }
}

export async function logout(accountId: string): Promise<void> {
  stopLiveSession(accountId);
  logger.info("Đã gỡ phiên", { accountId });
}

export function liveAccountIds(): string[] {
  return [...liveSessions.keys()];
}

// ===== Nạp lại phiên khi khởi động =====

export async function hydrate(accounts: ActiveAccount[]): Promise<void> {
  for (const acc of accounts) {
    try {
      const zalo = new ZaloCtor();
      // [zca-js] đăng nhập lại bằng credential đã lưu (không cần QR).
      const api: ZaloApi = await zalo.login(acc.credential as any);
      registerLiveSession(acc.account_id, acc.bot_id, api);
      logger.info("Nạp lại phiên OK", { accountId: acc.account_id });
    } catch (e) {
      logger.error("Nạp lại phiên thất bại -> expired", { accountId: acc.account_id, err: String(e) });
      void reportAccountStatus(acc.account_id, "expired");
    }
  }
}

// ===== Tiện ích =====

async function downloadToTemp(url: string): Promise<string> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`tải ảnh HTTP ${r.status}`);
  const buf = Buffer.from(await r.arrayBuffer());
  const file = path.join(os.tmpdir(), `zalo-img-${randomId()}.jpg`);
  await fs.writeFile(file, buf);
  return file;
}

async function safeCall<T>(fn: () => T | Promise<T>): Promise<T | undefined> {
  try {
    return await fn();
  } catch {
    return undefined;
  }
}

function randomId(): string {
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}
