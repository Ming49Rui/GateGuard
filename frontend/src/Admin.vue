<script setup lang="ts">
import AdvisorSettings from './AdvisorSettings.vue'
import { computed, ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElDialog, ElMessage } from './elements'
import { Plus, RefreshCw } from 'lucide-vue-next'
import { roleName, actions, date, namePattern, nameHint, useSession, confirmAction, type User, type Audit } from './store'
const store=useSession()
const audit=useRoute().path==='/audit'
const users=ref<User[]>([]), events=ref<Audit[]>([])
const keyword=ref(''), filter=ref(''), loaded=ref(false)
const statuses={active:'已启用',pending:'待审批',disabled:'已停用'}
const contains = (text:string)=>text.toLowerCase().includes(keyword.value.trim().toLowerCase())
const people = computed(()=>users.value.filter(u=>contains(u.username)&&(!filter.value||filter.value===u.status)))
const rows = computed(()=>events.value.filter(e=>contains([e.username,e.action,actions[e.action],e.detail].join(' '))))
const dialog=ref(false), target=ref<User>(), username=ref(''), password=ref(''), role=ref('rooter'), grant=ref(false)
async function load() {
  if (audit) events.value=(await store.api<{events:Audit[]}>('audit')).events
  else users.value=(await store.api<{users:User[]}>('users')).users
  loaded.value=true
}
function reload(){ load().catch(()=>{}) }
onMounted(reload)
function edit(u?:User) {
  target.value=u
  username.value=u?.username||''
  password.value=''
  role.value='rooter'
  grant.value=false
  dialog.value=true
}
function save() {
  store.mutate(async()=>{
    if (target.value) await store.api('users/'+target.value.id,{password:password.value})
    else await store.api('users',{username:username.value,password:password.value,role:role.value,services:grant.value?['collector']:[]})
    dialog.value=false
    ElMessage.success('已保存')
    await load()
  })
}
async function update(u:User,title:string,data:object){
  if (!await confirmAction(title,'确认对用户 '+u.username+' 执行“'+title+'”操作？')) return
  store.mutate(async()=>{
    await store.api('users/'+u.id,data)
    await load()
  })
}
</script>
<template>
  <AdvisorSettings v-if="!audit && store.admin"/>
  <article>
    <div class="row">
      <h3>{{audit?'操作记录':'平台账号'}} · {{audit?rows.length:people.length}}</h3>
      <div class="controls">
        <input type="search" v-model="keyword" :placeholder="audit?'搜索用户、操作或详情':'搜索用户名'">
        <select v-if="!audit" v-model="filter" aria-label="账号状态"><option value="">全部状态</option><option v-for="(text,key) in statuses" :key="key" :value="key">{{text}}</option></select>
        <button aria-label="刷新列表" @click="reload"><RefreshCw/></button>
        <button v-if="!audit" class="primary" @click="edit()"><Plus/>新建用户</button>
      </div>
    </div>
    <div class="table" v-if="audit && rows.length"><table>
      <thead><tr><th>操作时间</th><th>用户</th><th>操作</th><th>详情</th></tr></thead>
      <tbody><tr v-for="e in rows" :key="e.id"><td>{{date(e.ts)}}</td><td>{{e.username||'—'}}</td><td>{{actions[e.action]||e.action}}</td><td class="wrap">{{e.detail}}</td></tr></tbody>
    </table></div>
    <div class="table" v-else-if="!audit && people.length"><table>
      <thead><tr><th>用户名</th><th>角色</th><th>状态</th><th>服务权限</th><th>操作</th></tr></thead>
      <tbody><tr v-for="u in people" :key="u.id">
        <td><strong>{{u.username}}</strong></td><td>{{roleName(u.role)}} · {{u.role}}</td>
        <td><span class="tag" :class="{green:u.status==='active',amber:u.status==='pending'}">{{statuses[u.status]}}</span></td>
        <td>{{u.services.join(', ')||'—'}}</td>
        <td v-if="u.id===store.user?.id">当前账号</td>
        <td v-else>
          <button v-if="u.status!=='active'" class="link" @click="update(u,u.status==='pending'?'批准注册':'启用账号',{status:'active'})">{{u.status==='pending'?'批准注册':'启用'}}</button>
          <button v-if="u.status!=='disabled'" class="link red" @click="update(u,u.status==='pending'?'拒绝注册':'停用账号',{status:'disabled'})">{{u.status==='pending'?'拒绝注册':'停用'}}</button>
          <button v-if="u.role!=='superooter'" class="link" @click="update(u,u.services.length?'撤销 collector':'授权 collector',{services:u.services.length?[]:['collector']})">{{u.services.length?'撤销服务':'授权服务'}}</button>
          <button class="link" @click="edit(u)">重置密码</button>
        </td>
      </tr></tbody>
    </table></div>
    <div v-else class="empty">{{loaded?'暂无符合条件的记录':'尚未获取记录'}}</div>
    <ElDialog v-model="dialog" :title="target?'重置密码 · '+username:'新建用户'" width="430px" @closed="password=''">
      <form @submit.prevent="save">
        <template v-if="!target">
          <label>用户名<input v-model.trim="username" autocomplete="off" :pattern="namePattern" :title="nameHint" required maxlength="32"></label>
          <label>角色<select v-model="role"><option value="rooter">运维员 · rooter</option><option value="superooter">超级管理员 · superooter</option></select></label>
          <label v-if="role==='rooter'"><input type="checkbox" v-model="grant"> 授权 collector 采集服务</label><p v-else>超级管理员默认拥有全部服务权限。</p>
        </template>
        <label>{{target?'新密码':'初始密码'}}<input type="password" autocomplete="new-password" v-model="password" minlength="10" maxlength="128" placeholder="10–128 位" required></label>
        <button class="primary" :disabled="store.busy">确认保存</button>
      </form>
    </ElDialog>
  </article>
</template>
