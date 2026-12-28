import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { viteSingleFile } from 'vite-plugin-singlefile'
import { fileURLToPath } from 'node:url'
const local=path=>fileURLToPath(new URL(path,import.meta.url))
const serverOnly={
  name:'exclude-classroom-fixtures',
  generateBundle(){
    for(const id of this.getModuleIds()){
      if(/\/prototype\/(model\.js|classroom\.js|runtime\/demo\.js|App\.vue|Review\.vue|Student\.vue)$/.test(id)
          || id.includes('/superpowers/specs/examples/') || id.includes('/policies/')){
        this.error('正式构建意外引用了离线材料 '+id)
      }
    }
  }
}

export default defineConfig(({mode})=>{
  const demo=mode==='demo'
  return {
    plugins:[vue(),demo?viteSingleFile():serverOnly],
    resolve:{alias:{'#entry':local(demo?'./App.vue':'./WorkspaceApp.vue')}},
    server:{
      fs:{allow:demo?[local('.'),local('../docs/superpowers/specs/examples')]:[local('.')]},
      proxy:demo?undefined:{'/api':'http://127.0.0.1:8000'}
    },
    build:demo
      ? {outDir:'../output/preview',emptyOutDir:false,target:'es2022'}
      : {outDir:'dist',target:'es2022'}
  }
})
