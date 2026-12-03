import { defineConfig } from 'vite';

// The app is served under /app/ (web-api.md section 2); the API is proxied in development, where the
// backend runs with ENV=dev and sees a loopback peer.
export default defineConfig({
  base: '/app/',
  oxc: { jsx: { runtime: 'automatic', importSource: 'preact' } },
  build: {
    target: 'es2022',
    assetsInlineLimit: 0, // the CSP allows data: only for images; nothing is inlined
    sourcemap: false,
  },
  server: { proxy: { '/api': 'http://127.0.0.1:8080' } },
});
