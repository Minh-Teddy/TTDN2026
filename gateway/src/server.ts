/**
 * server — HTTP API nội bộ của Gateway. CHỈ dùng trong mạng docker.
 *
 * Auth: mọi route (trừ /health) yêu cầu header X-Gateway-Secret == config.secret.
 *
 * Python (admin) gọi: /internal/login/start, /internal/login/status, /internal/logout.
 * Python (webhook) gọi: /internal/send, /internal/send-image.
 */
import express, { type Request, type Response, type NextFunction } from "express";

import { config } from "./config.js";
import { logger } from "./logger.js";
import {
  startLogin,
  getLoginStatus,
  sendText,
  sendImage,
  logout,
} from "./sessionManager.js";

export function createServer() {
  const app = express();
  app.use(express.json({ limit: "1mb" }));

  app.get("/health", (_req, res) => res.json({ status: "ok" }));

  // ----- Auth guard -----
  app.use((req: Request, res: Response, next: NextFunction) => {
    if (req.header("X-Gateway-Secret") !== config.secret) {
      return res.status(401).json({ error: "unauthorized" });
    }
    next();
  });

  // ----- Đăng nhập QR (admin gọi) -----
  app.post("/internal/login/start", (req, res) => {
    const botId = String(req.body?.bot_id ?? "");
    if (!botId) return res.status(400).json({ error: "missing bot_id" });
    const loginId = startLogin(botId);
    res.json({ login_id: loginId });
  });

  app.get("/internal/login/status", (req, res) => {
    const loginId = String(req.query.login_id ?? "");
    const sess = getLoginStatus(loginId);
    if (!sess) return res.status(404).json({ error: "login_not_found" });
    res.json({
      status: sess.status,
      qr_image: sess.qrImage ?? null,
      account: sess.account
        ? { account_id: sess.account.accountId, display_name: sess.account.displayName }
        : null,
      // credential CHỈ trả về ở trạng thái success để Python mã hoá & lưu.
      credential: sess.status === "success" ? sess.credential ?? null : null,
      error: sess.error ?? null,
    });
  });

  // ----- Gửi tin (webhook gọi khi có câu trả lời từ Dify) -----
  app.post("/internal/send", async (req, res) => {
    const { account_id, thread_id, thread_type, text } = req.body ?? {};
    if (!account_id || !thread_id || !text) {
      return res.status(400).json({ error: "missing fields" });
    }
    const ok = await sendText(String(account_id), String(thread_id), Number(thread_type ?? 0), String(text));
    res.json({ ok });
  });

  app.post("/internal/send-image", async (req, res) => {
    const { account_id, thread_id, thread_type, image_url } = req.body ?? {};
    if (!account_id || !thread_id || !image_url) {
      return res.status(400).json({ error: "missing fields" });
    }
    const ok = await sendImage(String(account_id), String(thread_id), Number(thread_type ?? 0), String(image_url));
    res.json({ ok });
  });

  // ----- Gỡ phiên (admin gọi khi unlink) -----
  app.post("/internal/logout", async (req, res) => {
    const accountId = String(req.body?.account_id ?? "");
    if (!accountId) return res.status(400).json({ error: "missing account_id" });
    await logout(accountId);
    res.json({ ok: true });
  });

  app.use((err: any, _req: Request, res: Response, _next: NextFunction) => {
    logger.error("Lỗi không bắt được trong route", { err: String(err) });
    res.status(500).json({ error: "internal" });
  });

  return app;
}
