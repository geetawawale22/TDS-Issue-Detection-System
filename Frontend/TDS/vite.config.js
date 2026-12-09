import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig(({ command, mode }) => {
  // A build without the backend address would call http://<page host>:8000,
  // which fails on a deployed site; stop the build instead of shipping that.
  if (command === 'build') {
    const apiUrl = (loadEnv(mode, __dirname, 'VITE_').VITE_API_BASE_URL || '').trim()
    if (!apiUrl || apiUrl === 'REPLACE_ME') {
      throw new Error(
        `VITE_API_BASE_URL is not set for "${mode}" builds. Put the backend address in .env.${mode} ` +
        '(see .env.production), e.g. VITE_API_BASE_URL=https://tds-api.example.com',
      )
    }
  }

  return {
    plugins: [react()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    server: {
      host: true,
    },
  }
})
