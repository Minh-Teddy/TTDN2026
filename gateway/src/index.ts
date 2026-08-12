/**
 * index — bootstrap Gateway.
 *  1) mở HTTP server nội bộ.
 *  2) xin Python danh sách TK còn phiên -> nạp lại listener (hydrate).
 *  3) định kỳ dọn phiên login QR cũ.
 */
import { config } from "./config.js";
import { logger } from "./logger.js";
import { createServer } from "./server.js";
import { fetchActiveAccounts } from "./coreClient.js";
import { hydrate, sweepLoginSessions } from "./sessionManager.js";

async function main(): Promise<void> {
  const app = createServer();
  app.listen(config.port, () => {
    logger.info(`Zalo User Gateway lắng nghe cổng ${config.port}`);
  });

  // Nạp lại phiên sau khi Python sẵn sàng. Thử vài lần vì webhook có thể lên chậm hơn.
  void hydrateWithRetry();

  // Dọn phiên QR quá hạn mỗi 5 phút.
  setInterval(sweepLoginSessions, 5 * 60_000);
}

async function hydrateWithRetry(attempt = 1): Promise<void> {
  const accounts = await fetchActiveAccounts();
  if (accounts.length === 0 && attempt < 5) {
    // Có thể Python chưa lên / chưa có TK nào. Thử lại vài lần cách nhau 10s.
    setTimeout(() => void hydrateWithRetry(attempt + 1), 10_000);
    return;
  }
  if (accounts.length > 0) {
    logger.info(`Nạp lại ${accounts.length} phiên Zalo User`);
    await hydrate(accounts);
  }
}

main().catch((e) => {
  logger.error("Gateway crash khi khởi động", { err: String(e) });
  process.exit(1);
});
