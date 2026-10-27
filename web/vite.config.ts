import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { output: { manualChunks(id) {
    if (id.includes("commonjsHelpers") || /node_modules\/(react|react-dom|react-router|react-router-dom|scheduler)\//.test(id)) return "vendor";
    if (id.includes("/node_modules/recharts/")) return "charts";
    if (id.includes("/node_modules/react-markdown/") || id.includes("/node_modules/remark-gfm/")) return "markdown";
  } } } },
  server: {
    host: "0.0.0.0",
    port: 5173,
  },
});
