<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElDialog } from './elements'
import { LayoutDashboard, PanelLeft, ClipboardCheck, FlaskConical, History, Users, ScrollText, LogOut, RefreshCw, KeyRound, X, Radio } from 'lucide-vue-next'
import Auth from './Auth.vue'
import { modeName, roleName, useSession } from './store'

const store = useSession(), route = useRoute(), router = useRouter()
const collapsed = ref(false), opened = ref(false), ready = ref(false), change = ref(false)
const old = ref(''), password = ref('')
const menu = computed(()=>[
  {path:'/', name:store.admin?'管理概览':'我的工作台', icon:LayoutDashboard},
  {path:'/experiment', name:'实验控制台', icon:FlaskConical},
  ...(store.admin ? [{path:'/review', name:'策略审批', icon:ClipboardCheck}] : []),
  {path:'/history', name:'实验记录', icon:History},
  ...(store.admin ? [{path:'/users',name:'用户管理',icon:Users},{path:'/audit',name:'操作审计',icon:ScrollText}] : []),
])
const current = computed(()=>menu.value.find(i=>i.path===route.path || (i.path==='/experiment' && route.path.startsWith('/experiment/'))))
let timer: number
watch(()=>store.user?.id,(id,_,cleanup)=>{
  if (!id) return
  let update = 0
  const url = new URL('/api/updates',location.href)
  url.protocol = location.protocol==='https:'?'wss:':'ws:'
  const ws = new WebSocket(url)
  ws.onmessage = event=>{
    if (event.data==='refresh' && !update) {
      update = window.setTimeout(()=>{
        update = 0
        store.refresh()
      },180)
    }
  }
  cleanup(()=>{ clearTimeout(update); ws.close() })
})
async function poll() {
  if (store.user && !document.hidden && !store.busy) await store.refresh()
  timer = window.setTimeout(poll,2500)
}
onMounted(async()=>{
  try { await store.restore() } catch { /* login remains available */ }
  ready.value = true
  poll()
})
onUnmounted(()=>clearTimeout(timer))
watch([()=>store.user?.id,()=>route.path],([id])=>{
  opened.value = false
  if (id && !current.value) router.replace('/')
  if (!id) { change.value=false; old.value=password.value='' }
})
function logout(reset=false) {
  store.mutate(async()=>{
    if (reset) {
      await store.api('password',{old_password:old.value,password:password.value})
      ElMessage.success('已修改密码，请重新登录')
    } else await store.api('logout',{})
    store.session()
    router.replace('/')
  })
}
</script>
<template>
  <div v-if="!ready" class="empty">正在载入控制台…</div>
  <Auth v-else-if="!store.user"/>
  <div v-else class="shell" :class="{collapsed,opened}">
    <div v-if="opened" class="veil" @click="opened=false"></div>
    <aside>
      <div class="brand"><img src="/mark.svg" alt="GateGuard"><span>GateGuard</span><button class="mobile" aria-label="关闭菜单" @click="opened=false"><X/></button></div>
      <nav>
        <template v-for="(item,i) in menu" :key="item.path">
          <small v-if="i===0 || item.path==='/users'">{{i?'系统管理':'安全工作区'}}</small>
          <RouterLink :to="item.path" :class="{selected:current===item}" :title="item.name" @click="opened=false">
            <component :is="item.icon"/><span>{{ item.name }}</span>
            <b v-if="item.path==='/review' && store.pending.length">{{store.pending.length}}</b>
          </RouterLink>
        </template>
      </nav>
      <div class="identity"><b>{{store.user.username.slice(0,1).toUpperCase()}}</b><span>{{store.user.username}}<small>{{roleName(store.user.role)}} · {{store.user.role}}</small></span></div>
    </aside>
    <main>
      <header>
        <button class="desktop" aria-label="折叠菜单" @click="collapsed=!collapsed"><PanelLeft/></button>
        <button class="mobile" aria-label="打开菜单" @click="opened=true"><PanelLeft/></button>
        <span class="wide">电力边缘安全管理平台　/　</span><strong>{{current?.name}}</strong>
        <span class="tag" :class="store.mode==='offline'?'amber':'green'"><Radio/>{{modeName(store.mode)}}</span>
        <button title="刷新" aria-label="刷新" @click="store.refresh"><RefreshCw/></button>
        <button title="修改密码" aria-label="修改密码" @click="change=true"><KeyRound/></button>
        <button title="退出登录" aria-label="退出登录" @click="logout()"><LogOut/><span class="wide">退出登录</span></button>
      </header>
      <div class="workspace">
        <div class="notice" v-if="store.syncError">{{store.syncError}} · 上次同步 {{store.synced||'尚未成功'}}，当前保护状态无法确认</div>
        <RouterView v-if="current" :key="route.path"/>
      </div>
    </main>
    <ElDialog v-model="change" title="修改密码" width="410px" @closed="old=password=''">
      <form @submit.prevent="logout(true)">
        <label>当前密码<input type="password" v-model="old" autocomplete="current-password" required></label>
        <label>新密码<input type="password" v-model="password" autocomplete="new-password" required minlength="10" maxlength="128" placeholder="10–128 位"></label>
        <button class="primary" :disabled="store.busy">修改并重新登录</button>
      </form>
    </ElDialog>
  </div>
</template>
