<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, UserRound, LockKeyhole, Eye, EyeOff, ShieldCheck } from 'lucide-vue-next'
import { namePattern, nameHint, useSession } from './store'
import GridArt from './GridArt.vue'

const store = useSession()
const register = ref(false), username = ref(''), password = ref(''), again = ref(''), visible = ref(false), hint = ref('')
function toggle() {
  register.value = !register.value
  visible.value = false
  password.value = again.value = hint.value = ''
}
function submit() {
  hint.value = ''
  if (register.value && password.value!==again.value) { hint.value='两次输入的密码不一致'; return }
  const data={username:username.value,password:password.value}
  store.mutate(async()=>{
    if (register.value) {
      await store.api('register',data)
      toggle()
      hint.value='申请已提交，请等待管理员审核后登录。'
    } else {
      await store.login(data)
      await store.refresh()
    }
  })
}
</script>
<template>
  <div class="auth">
    <section>
      <div class="brand"><img src="/mark.svg" alt="">GateGuard</div>
      <div class="intro">
        <small>POWER GRID　 /　 EDGE SECURITY</small>
        <h1>电力边缘安全管理平台</h1>
        <p>监测采集服务的文件访问，审核权限，验证故障恢复。</p>
      </div>
      <GridArt/>
      <div class="foot"><ShieldCheck/> 文件访问控制　 ·　策略审核　 ·　数据恢复</div>
    </section>
    <form @submit.prevent="submit">
      <div class="brand mobile"><img src="/mark.svg" alt="">GateGuard</div>
      <h2>{{register?'申请账号':'登录控制台'}}</h2>
      <p>{{register?'注册运维员，服务权限由管理员分配。':'使用你的 GateGuard 账号登录'}}</p>
      <label>用户名<div class="field"><UserRound/><input required autocomplete="username" v-model.trim="username" :pattern="register?namePattern:undefined" :title="register?nameHint:''" placeholder="请输入用户名" maxlength="32"></div></label>
      <small v-if="register">{{nameHint}}</small>
      <label>密码<div class="field"><LockKeyhole/><input required :autocomplete="register?'new-password':'current-password'" v-model="password" :type="visible?'text':'password'" :placeholder="register?'10–128 位':'请输入密码'" :minlength="register?10:1" maxlength="128"><button type="button" :aria-label="visible?'隐藏密码':'显示密码'" @click="visible=!visible"><EyeOff v-if="visible"/><Eye v-else/></button></div></label>
      <label v-if="register">确认密码<div class="field"><LockKeyhole/><input type="password" required autocomplete="new-password" v-model="again" placeholder="请再次输入密码"></div></label>
      <div v-if="hint" class="notice">{{hint}}</div>
      <button class="primary" :disabled="store.busy">{{store.busy?'处理中…':register?'提交申请':'登 录'}}<ArrowRight/></button>
      <div class="center">{{register?'已有账号？':'还没有账号？'}}<button class="link" type="button" @click="toggle" :disabled="store.busy">{{register?'返回登录':'申请注册'}}</button></div>
    </form>
  </div>
</template>
