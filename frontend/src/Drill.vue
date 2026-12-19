<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ShieldCheck, Server, Layers } from 'lucide-vue-next'
import { useSession, date, confirmAction } from './store'

const store = useSession()
const cases = [
  {key:'guard', title:'Guard 退出', icon:ShieldCheck, note:'保留 Runner，重建权限管理进程。'},
  {key:'runner', title:'Runner 退出', icon:Server, note:'由系统重启运行服务，清理旧任务。'},
  {key:'both', title:'两者同时退出', icon:Layers, note:'检查两个进程退出后，内核是否还在拦截。'},
]
type Result = {
  state:string; kind?:string; started?:string; steps:{message:string;seconds:number}[]
  guard?:number; runner?:number; new_guard?:number; new_runner?:number
  allowed?:number; denied?:number; ready_ms?:number; previous?:string
}
const authorized = computed(()=>store.admin && store.user?.username==='superrooter' && store.mode==='linux')
const result = ref<Result>({state:'idle',steps:[]})
const loading = ref(true), error = ref(false)
const busy = computed(()=>loading.value || result.value.state==='running')
const selected = computed(()=>cases.find(item=>item.key===result.value.kind))
const labels:Record<string,string> = {idle:'等待选择',running:'正在验证',passed:'验证通过',failed:'验证失败'}
let timer:number, alive=true
async function sync(kind?:string){
  if (!authorized.value || !alive) return
  clearTimeout(timer)
  try {
    result.value = await store.api<Result>('drill', kind ? {kind}:undefined, !kind)
    error.value=false
  } catch { error.value=true }
  finally {
    loading.value=false
    if (alive) timer=window.setTimeout(()=>sync(),result.value.state==='running'?450:3500)
  }
}
async function start(item:typeof cases[number]){
  if (!await confirmAction('开始演示',item.title+'。将强制结束临时测试进程，演示期间不能启动其他实验。')) return
  loading.value=true
  await sync(item.key)
}
onMounted(()=>sync())
onUnmounted(()=>{alive=false;clearTimeout(timer)})
</script>
<template>
<section class="drill" v-if="authorized">
  <article class="hero">
    <small>LINUX · 隔离验证</small>
    <h2>管理进程退出后，文件还安全吗？</h2>
    <p>用临时三服务实例回放公开数据，模拟审批并发布隔离策略。所有信号只发给测试进程。正式审批和实验历史保持不变。</p>
  </article>
  <p v-if="store.running">请先结束当前实验，再启动演示。</p>
  <div class="choices">
    <article v-for="item in cases" :key="item.key" :class="{chosen:selected===item}">
      <component :is="item.icon" :size="23"/><h3>{{item.title}}</h3>
      <p>{{item.note}}</p>
      <button class="primary" :disabled="busy || !!store.running || error" @click="start(item)">
        {{busy && selected===item?'验证中…':'开始演示'}}
      </button>
    </article>
  </div>
  <article aria-live="polite">
    <div class="row"><h3>{{selected?.title || '最近一次演示'}}</h3>
      <span class="tag" :class="{green:!error && result.state==='passed'}">{{error?'状态未知，正在重连':labels[result.state]}}</span>
      <small v-if="result.started">{{date(result.started)}}</small></div>
    <p v-if="result.state==='idle'">选择一种故障，查看实际访问结果和重建时间。</p>
    <p v-if="result.state==='failed'">未完成全部验证，请查看运行服务日志。下方仅列出已执行步骤。</p>
    <template v-if="result.kind">
      <div class="metrics">
        <div>正常读成功<strong>{{result.allowed??'—'}}</strong></div>
        <div>越权读被拒绝<strong>{{result.denied??'—'}}</strong></div>
        <div>恢复耗时<strong>{{result.ready_ms?(result.ready_ms/1000).toFixed(2)+' 秒':'—'}}</strong></div>
      </div>
      <p v-if="result.guard">Guard PID　{{result.guard}} → {{result.new_guard??'…'}}　 ·　Runner PID　{{result.runner}} → {{result.new_runner??'…'}}</p>
      <div class="event" v-for="s in result.steps" :key="s.message"><code>+{{s.seconds.toFixed(2)}} s</code>{{s.message}}</div>
      <p>以实际文件读取结果判定。故障期间审计可能不完整。恢复后须新建实验并重新审批。</p>
    </template>
  </article>
</section>
</template>
<style scoped>
.drill{display:grid;gap:18px;width:100%;min-width:0}
.hero{background:linear-gradient(115deg,#102744,#18447c);color:white;padding:26px}
.hero small{color:#86d8ff;letter-spacing:2px}
.hero h2{margin:12px 0;font-size:23px}
.drill p{line-height:1.7;margin:12px 0;color:var(--muted)}
.hero p{color:#d0e4fc;margin:0}
.choices,.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.choices article{display:flex;flex-direction:column;align-items:flex-start;gap:8px}
.choices svg.lucide,.metrics strong{color:var(--blue)}
.choices p{margin:0 0 8px;flex:1}
.chosen{outline:2px solid var(--blue)}
.metrics{margin:18px 0;background:#081b32;padding:18px;border-radius:12px;color:#b0c6df}
.metrics strong{display:block;font-size:22px;margin-top:6px}
.event{display:flex;gap:16px;overflow-wrap:anywhere;border-top:1px solid var(--border);padding:11px 0}
.event code{color:var(--blue);min-width:78px}
@media(max-width:760px){.choices{grid-template-columns:1fr}.metrics{font-size:12px;padding:10px}.metrics strong{font-size:16px}}
</style>
