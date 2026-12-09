import { defineConfig } from 'vitest/config';
import { fileURLToPath } from 'node:url';
export default defineConfig({
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  define: { __APP_VERSION__: JSON.stringify('fixture') },
  test: { environment: 'happy-dom', setupFiles: ['./src/testing/all-locales.ts'], fileParallelism: false },
});
