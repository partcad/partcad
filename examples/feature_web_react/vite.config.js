import path from 'node:path'

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  // Relative addresses, so that the site works wherever it is put: GitHub Pages
  // serves it below '/<repository>/'.
  base: './',
  plugins: [react()],
  // The home page quotes files of the package next door ('feature_interface').
  server: { fs: { allow: [path.resolve(import.meta.dirname, '../..')] } }
})
