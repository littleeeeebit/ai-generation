import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  // Fixed port: it is on the backend's origin allowlist, and Tauri's devUrl points here.
  // src-tauri/target holds locked build files that crash the watcher on Windows (EBUSY), and so do
  // the temporary folders a file editor stages between rename, which the watcher must not follow.
  server: { port: 5173, strictPort: true, watch: { ignored: ['**/src-tauri/**', '**/*.tmpdir/**', '**/.*.tmpdir/**'] } },
  clearScreen: false,
})
