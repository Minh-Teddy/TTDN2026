import { message } from "antd";

// Tương đương toast() cũ. (Backlog §9: chuyển sang App.useApp() để hợp theme động.)
export const toast = {
  info: (m: string) => message.info(m),
  success: (m: string) => message.success(m),
  error: (m: string) => message.error(m, 5),
};
