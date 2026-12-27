import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { viteSingleFile } from 'vite-plugin-singlefile'
import { fileURLToPath } from 'node:url'
export default defineConfig({
  plugins:[vue(),viteSingleFile()],
  server:{fs:{allow:[fileURLToPath(new URL('.',import.meta.url)),fileURLToPath(new URL('../docs/superpowers/specs/examples',import.meta.url))]}},
  build:{outDir:'../output/preview',emptyOutDir:false,target:'es2022'}
})
