import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  // Fixed port: it is on the backend's origin allowlist, and Tauri's devUrl points here.
  server: { port: 5173, strictPort: true },
  clearScreen: false,
})
