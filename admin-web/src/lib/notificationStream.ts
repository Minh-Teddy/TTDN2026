// Client SSE cho /notifications/stream (backend: app/admin/routes/notifications.py).
//
// KHÔNG dùng EventSource gốc: EventSource không cho set header tuỳ ý, mà auth
// của backend đi qua "Authorization: Bearer <token>" (xem api/client.ts) —
// nên tự đọc ReadableResponse bằng fetch() rồi parse khung SSE thủ công.

import { getToken } from "../api/client";
import type { Notification } from "../api/types";

const RECONNECT_DELAY_MS = 3000;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Mở kết nối, tự reconnect khi rớt. Trả về hàm để đóng kết nối (gọi trong cleanup của effect). */
export function openNotificationStream(onNotification: (n: Notification) => void): () => void {
  const controller = new AbortController();
  let stopped = false;

  async function connectLoop() {
    while (!stopped) {
      const token = getToken();
      if (!token) {
        await sleep(RECONNECT_DELAY_MS);
        continue;
      }
      try {
        const res = await fetch("/notifications/stream", {
          headers: { Authorization: "Bearer " + token },
          signal: controller.signal,
        });
        if (res.status === 401) {
          // Token hết hạn/không hợp lệ -> chờ AuthContext xử lý đăng xuất qua
          // request REST kế tiếp (client.ts onUnauthorizedHandler), không tự
          // retry vô hạn với token đã chết.
          return;
        }
        if (!res.ok || !res.body) {
          await sleep(RECONNECT_DELAY_MS);
          continue;
        }
        await readEvents(res.body, onNotification);
      } catch (err) {
        if (controller.signal.aborted) return;
        void err; // mất mạng/server restart -> rơi xuống retry bên dưới
      }
      if (!stopped) await sleep(RECONNECT_DELAY_MS);
    }
  }

  async function readEvents(
    body: ReadableStream<Uint8Array>,
    onEvent: (n: Notification) => void,
  ) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (!stopped) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let sepIndex: number;
      while ((sepIndex = buffer.indexOf("\n\n")) !== -1) {
        const rawEvent = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        const dataLine = rawEvent.split("\n").find((line) => line.startsWith("data: "));
        if (!dataLine) continue; // dòng ": ping" (heartbeat) hoặc rỗng -> bỏ qua
        try {
          onEvent(JSON.parse(dataLine.slice("data: ".length)) as Notification);
        } catch {
          // payload hỏng -> bỏ event này, không làm chết cả stream
        }
      }
    }
  }

  void connectLoop();

  return () => {
    stopped = true;
    controller.abort();
  };
}
