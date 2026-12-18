import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const server = process.env.HACKER_TOM_API ?? 'http://localhost:8000'
const proxy = { '/api': server, '/mcp': server, '/demo-company': server, '/demo/': server, '/openapi.json': server, '/docs': server }

export default defineConfig({
  plugins: [react()],
  server: { host: true, allowedHosts: ['.trycloudflare.com'], fs: { allow: ['.', '../design'] }, proxy },
  preview: { host: true, allowedHosts: ['.trycloudflare.com'], proxy },
})
