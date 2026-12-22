import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

// Strict CSP for the production build. The dev server needs inline scripts for HMR,
// so the policy is injected only when building.
const productionCsp = (): Plugin => ({
  name: 'corpus-csp',
  apply: 'build',
  transformIndexHtml(html) {
    const csp = [
      "default-src 'self'",
      "script-src 'self'",
      "style-src 'self'",
      "img-src 'self' data:",
      "font-src 'self'",
      // Meeting recordings are played from a blob: fetched with the session (never a public URL).
      "media-src 'self' blob:",
      "connect-src 'self'",
      "object-src 'none'",
      "base-uri 'none'",
      "form-action 'self'",
      "frame-ancestors 'none'",
    ].join('; ')
    return html.replace('<head>', `<head>\n    <meta http-equiv="Content-Security-Policy" content="${csp}" />`)
  },
})

export default defineConfig({
  plugins: [react(), tailwindcss(), productionCsp()],
  server: {
    host: 'localhost',
    port: 5173,
    strictPort: true,
    proxy: {
      // Same-origin API: cookies stay SameSite=Strict and no CORS is needed.
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
  build: { sourcemap: false },
})
