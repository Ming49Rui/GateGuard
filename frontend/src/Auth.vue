<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, UserRound, LockKeyhole, Eye, EyeOff } from 'lucide-vue-next'
import { namePattern, nameHint, useSession } from './store'
import school from './images/shiep.png?inline'
import landscape from './images/grid-night.webp?inline'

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
  <div class="gateway">
    <img class="landscape" :src="landscape" alt="">
    <img class="school" :src="school" alt="上海电力大学">
    <section class="intro">
      <small>POWER GRID SECURITY</small>
      <h1>电力智卫</h1><p style="font-size:clamp(16px,1.3vw,22px);color:#c9eaff">基于大模型与 eBPF 的电力监测应用动态授权系统</p>
    </section>
    <form @submit.prevent="submit">
      <div class="brand"><img src="/mark.svg" alt="">GateGuard</div>
      <div>
        <h2>{{register?'申请账号':'登录控制台'}}</h2>
        <p>{{register?'申请运维员账号，服务权限由管理员分配。':'双账号演示请分别使用普通窗口和无痕窗口。'}}</p>
      </div>
      <label>用户名<div class="field"><UserRound/><input required autocomplete="username" v-model.trim="username" :pattern="register?namePattern:undefined" :title="register?nameHint:''" placeholder="请输入用户名" maxlength="32"></div></label>
      <small class="hint" v-if="register">{{nameHint}}</small>
      <label>密码<div class="field"><LockKeyhole/><input required :autocomplete="register?'new-password':'current-password'" v-model="password" :type="visible?'text':'password'" :placeholder="register?'10–128 位':'请输入密码'" :minlength="register?10:1" maxlength="128"><button type="button" :aria-label="visible?'隐藏密码':'显示密码'" @click="visible=!visible"><EyeOff v-if="visible"/><Eye v-else/></button></div></label>
      <label v-if="register">确认密码<div class="field"><LockKeyhole/><input type="password" required autocomplete="new-password" v-model="again" placeholder="请再次输入密码"></div></label>
      <div v-if="hint" class="notice">{{hint}}</div>
      <button class="primary" :disabled="store.busy">{{store.busy?'处理中…':register?'提交申请':'登录'}}<ArrowRight/></button>
      <div class="center">{{register?'已有账号？':'还没有账号？'}}<button class="link" type="button" @click="toggle" :disabled="store.busy">{{register?'返回登录':'申请注册'}}</button></div>
    </form>
  </div>
</template>
<style scoped>
.gateway {
  --accent:#55d9ff;
  min-height:100dvh; display:grid; align-items:center;
  grid-template-columns:1fr clamp(392px,31vw,475px);
  padding:48px 8.3% 48px 6.6%; position:relative; isolation:isolate;
  color:#f3f9ff; background:#020d2d; overflow:hidden;
}
.gateway>img.landscape {
  position:absolute; inset:0; width:100%; height:100%; object-fit:cover;
  object-position:42% 45%; z-index:-1;
}
.school {position:absolute; left:6.6%; top:5.5%; width:clamp(198px,15.5vw,280px)}
.intro {position:absolute; left:6.6%; top:18%; text-shadow:0 3px 15px #031136}
.intro small {display:flex; align-items:center; gap:12px; color:#6ce2ff; letter-spacing:.2em; font:600 clamp(11px,.88vw,15px)/1.6 'Segoe UI',sans-serif; letter-spacing:.21em}
.intro small:before {content:""; width:32px; height:2px; background:currentColor}
.intro h1 {margin-top:12px; font-size:clamp(32px,3.18vw,64px); letter-spacing:.07em; line-height:1.24}
.gateway form {
  position:relative; grid-column:2; padding:clamp(30px,3vw,48px);
  background:linear-gradient(130deg,#10264ecf,#081734d9 62%,#092044c9);
  border:1px solid #7cbfff42; border-radius:22px; box-shadow:0 32px 90px #01061880,inset 0 1px 0 #96ceff0d;
  backdrop-filter:blur(22px); overflow:hidden;
}
.gateway form:before {content:""; position:absolute; top:0; left:14%; right:14%; height:1px; background:linear-gradient(90deg,transparent,#85e4ffbb,transparent)}
.brand {font:650 24px 'Segoe UI',sans-serif; letter-spacing:-.5px; gap:10px}
.brand img {width:32px}
.gateway h2 {font-size:clamp(24px,1.9vw,32px); margin:12px 0 5px; letter-spacing:.04em; font-weight:600}
.gateway p,.gateway small:not(.intro small),.center {font-size:14px; color:#a3b9d8}
.gateway label {color:#d9e7fa; font-size:14px}
.field {display:flex; align-items:center; gap:12px; height:50px; padding:0 15px; background:#03122c87; border:1px solid #395475; border-radius:9px; color:#91add2}
.field:focus-within {color:var(--accent); border-color:var(--accent); box-shadow:0 0 0 3px #38c9ff18}
.field input:not([type=checkbox]) {background:transparent; border:0; color:#f0f7ff; padding:0; margin:0; height:100%; box-shadow:none; font-size:15px; color-scheme:dark}
.field input::placeholder {color:#859ab9}
.field button {padding:5px}
.field button:hover,.link {color:var(--accent)}
.gateway .primary {min-height:49px; border-radius:9px; margin-top:7px; font-size:16px; background:linear-gradient(108deg,#1a62f1,#0588f5 64%,#009fdf); box-shadow:0 9px 27px #0063fe3d}
.gateway .primary:hover {filter:brightness(1.14)}
.gateway .primary svg {transition:transform .2s}
.gateway .primary:hover svg {transform:translateX(4px)}
.gateway .hint {margin-top:-13px}
@media(max-width:980px) {
  .gateway {padding-right:4%; grid-template-columns:1fr 370px}
  .intro,.school {left:4.5%}
  .intro h1 {font-size:3.35vw}
  .intro small {letter-spacing:.13em; font-size:10px}
}
@media(max-width:760px) {
  .gateway {display:flex; flex-direction:column; justify-content:center; padding:36px 20px; gap:26px}
  .school {position:static; width:188px}
  .gateway>img.landscape {opacity:.5; object-position:30% center}
  .intro {display:none}
  .gateway form {width:min(410px,100%); padding:28px 24px; gap:17px}
  .gateway h2 {margin:4px 0}
}
@media(min-aspect-ratio: 2/1) and (min-width:761px) {
  .gateway>img.landscape {object-fit:contain; object-position:15% center}
}
</style>
