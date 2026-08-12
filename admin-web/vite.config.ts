import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: { outDir: "dist", emptyOutDir: true },
  server: {
    proxy: {
      "^/(auth|bots|monitoring|notifications|knowledge|chat|facebook|zalo|lazada|admin|health)(/|$)": {
        target: "http://localhost:8102",
        changeOrigin: true,
      },
    },
  },
});
