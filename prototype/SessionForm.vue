<script setup>
import {ref} from 'vue'
import {ArrowRight, Origami} from 'lucide-vue-next'

defineProps({busy:Boolean,error:String,ready:Boolean})
const emit=defineEmits(['login','retry'])
const account=ref('')
const password=ref('')
function submit(){
  emit('login',account.value,password.value)
  password.value=''
}
</script>
<template>
<div class="session-page">
 <header class="topbar"><span class="identity"><Origami/>知序</span></header>
 <main>
  <form @submit.prevent="submit">
   <h1>登录知序</h1>
   <label>账号<input v-model="account" autocomplete="username" required autofocus :disabled="busy||!ready"></label>
   <label>密码<input v-model="password" autocomplete="current-password" type="password" required :disabled="busy||!ready"></label>
   <p v-if="error" role="alert">{{error}}</p>
   <button v-if="ready" type="submit" class="solid" :disabled="busy">{{busy?'正在登录…':'登录'}}<ArrowRight/></button>
   <button v-else class="plain" type="button" :disabled="busy" @click="emit('retry')">{{busy?'正在连接…':'重新连接'}}</button>
  </form>
 </main>
</div>
</template>
<style scoped>
.session-page main{min-height:calc(100dvh - var(--bar));display:grid;place-items:center;padding:32px 18px 12vh;background-color:#f4f6fa;background-image:radial-gradient(#dfe4ec .7px,transparent .7px);background-size:18px 18px}
form{background:white;border:1px solid var(--line);border-radius:9px;padding:clamp(24px,5vw,40px);width:min(100%,410px);box-shadow:0 4px 18px #1520320a}
h1{font-size:26px;margin-bottom:26px}
label{display:block;font-size:14px;font-weight:500;margin-top:18px}
input{display:block;margin-top:7px;width:100%;height:46px;padding:0 12px;color:var(--ink);border:1px solid #c6cdd8;border-radius:6px;font-size:16px}
p{color:#99351c;margin-top:16px}
button{width:100%;min-height:46px;margin-top:26px;font-size:16px}
@media(max-width:730px){.session-page .topbar{height:60px;padding-top:0}.session-page main{min-height:calc(100dvh - 60px)}}
</style>
