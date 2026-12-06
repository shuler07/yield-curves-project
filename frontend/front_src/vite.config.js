import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const frontend = fileURLToPath(new URL('..', import.meta.url));
const apiDocs = fileURLToPath(new URL('../../docs/api', import.meta.url));

export default defineConfig({
    plugins: [react()],
    server: {
        host: '127.0.0.1',
        port: 5173,
        fs: { allow: [frontend, apiDocs] },
        proxy: {
            '/api/': {
                target: 'http://127.0.0.1:8000',
                rewrite: (path) => path.replace(/^\/api/, ''),
            },
        },
    },
    preview: {
        host: '127.0.0.1',
    },
});
