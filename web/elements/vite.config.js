import { defineConfig } from 'vite'

// The build for a <script> tag: everything in it, and three.js in a file beside
// it that is loaded by the first model. What a bundler takes is made by 'tsc'.
export default defineConfig({
  build: {
    outDir: 'dist/standalone',
    lib: {
      entry: 'src/index.ts',
      formats: ['es'],
      fileName: () => 'partcad.js'
    },
    minify: true,
    sourcemap: false,
    rolldownOptions: { output: { chunkFileNames: 'partcad-[name].js' } }
  }
})
