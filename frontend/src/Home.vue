<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Activity, ArrowUpRight, ArrowRight, ChevronRight, CircleCheck, Clock3, Database, FileLock2, Maximize, Minimize, Network, Plus, ShieldBan, ShieldCheck, ShieldQuestion, XCircle, Zap } from 'lucide-vue-next'
import { datasetName, tasks, actions, date, phases, terminal, useSession, reviewHint } from './store'
import GridArt from './GridArt.vue'
import Chart from './Chart.vue'
import './overview.css'

const store = useSession()
const run = computed(()=>store.active || store.runs[0])
const current = computed(()=>!!store.active)
const power = computed(()=>run.value?.service==='power')
const measured = computed(()=>run.value?.dataset==='uci235')
const offline = computed(()=>store.mode==='offline' || run.value?.mode==='offline')
const unknown = computed(()=>!!store.syncError || !!run.value?.guard_failure ||
  (current.value && run.value?.message?.includes('无法确认实验状态')))
const guarded = computed(()=>current.value && !unknown.value && !offline.value && !!run.value?.protection)
const badge = computed(()=>{
  if(unknown.value) return '状态待确认'
  if(offline.value) return '离线模拟 · 无内核保护'
  if(!run.value) return store.synced?'暂无实验':'正在同步'
  if(guarded.value) return '内核保护生效'
  return phases[run.value.phase] || run.value.phase
})
const stage = computed(()=>!store.synced && !run.value?'等待同步': current.value?'当前实验':run.value?'最近实验':'尚未启动')
const scenario = computed(()=>run.value?datasetName(run.value)+(run.value.task?' · '+tasks[run.value.task]:''):'待选择')
const viewRun = computed(()=>run.value ? '/experiment/'+encodeURIComponent(run.value.id) : '/experiment')
const next = computed(()=>{
  const r=run.value
  if(!r || terminal(r)) return {href:'/experiment',label:'新建实验'}
  const can=(name:string)=>r.allowed_actions.includes(name)
  const label=can('approve')?'核对权限':can('publish')?'查看待发布策略':can('submit')?'核对并提交':'查看当前实验'
  return {href:viewRun.value,label}
})
const samples=computed(()=>run.value?.counts?.samples)
const metrics=computed(()=>{
  const r=run.value
  return [
    {icon:Database,label:'采集样本',value:samples.value,unit:power.value?(r?.dataset==='kelmarsh'?'/ 90 条':'/ 96 条'):'条'},
    r?.dataset==='ett'?{icon:Zap,label:'最近油温',value:r.telemetry.at(-1)?.oil_temperature,unit:'原始值'}:
    r?.dataset==='kelmarsh'?{icon:Zap,label:'最近功率',value:r.telemetry.at(-1)?.active_power_kw,unit:'kW'}:
    measured.value ? {icon:Zap,label:'累计用电',value:r?.demand?.energy_kwh.toFixed(2),unit:'kWh'} :
      {icon:Zap,label:'最近电压',value:r?.telemetry.at(-1)?.voltage_v?.toFixed(1),unit:'V'},
    {icon:Activity,label:'文件访问',value:r?.counts?.events,unit:'次'},
    {icon:ShieldBan,label:'越权拦截',value:r?.counts?.blocked,unit:'次'},
  ]
})
const roles=[
  {key:'collector',name:'采集'}, {key:'analyzer',name:'分析'}, {key:'reporter',name:'报告'},
] as const
const selected=ref(2)
watch(()=>run.value?.id,()=>{ selected.value=2 })
const role=computed(()=>roles[selected.value])
function record(name:string){ return run.value?.stages?.find(s=>s.name===name) }
const detail=computed(()=>record(role.value.name))
const rules=computed(()=>run.value?.rules.filter(r=>r.subject===role.value.key) || [])
const revoked=computed(()=>!!run.value?.initial_epoch && !!run.value.guard_epoch && run.value.guard_epoch>run.value.initial_epoch)
const events=computed(()=>run.value?.events.slice(-8).reverse() ?? [])
const feedLabel=(a:string)=>actions[a]||phases[a]||a
const presentation=ref(false)
const board=ref<HTMLElement>()
function leave(){ if(!document.fullscreenElement) presentation.value=false }
function escape(e:KeyboardEvent){ if(e.key==='Escape') presentation.value=false }
async function project() {
  if(presentation.value){
    if(document.fullscreenElement===board.value) await document.exitFullscreen()
    presentation.value=false
    return
  }
  presentation.value=true
  try { await board.value?.requestFullscreen?.() } catch { /* The expanded layout works in a window too. */ }
}
onMounted(()=>{
  document.addEventListener('fullscreenchange',leave)
  document.addEventListener('keydown',escape)
})
onUnmounted(()=>{
  document.removeEventListener('fullscreenchange',leave)
  document.removeEventListener('keydown',escape)
})
</script>

<template>
  <div class="monitoring" :class="{presentation}" ref="board">
    <div class="overview-title">
      <div>
        <div class="overview-heading">
          <h1>{{presentation?'GateGuard · ':''}}电力安全总览</h1>
          <span class="guard-state" :class="{safe:guarded,uncertain:unknown||offline}">
            <ShieldCheck v-if="guarded"/><ShieldQuestion v-else-if="unknown||offline"/><Clock3 v-else-if="current"/>
            <CircleCheck v-else-if="run?.phase==='completed'"/>{{badge}}
          </span>
        </div>
        <div v-if="run" class="context-line">
          {{stage}}<span>{{scenario}}</span><code :title="run.id">{{run.id}}</code>
        </div>
        <p v-else>从实验控制台发起采集，查看文件访问和拦截情况。</p>
      </div>
      <div class="overview-actions">
        <button class="project" :title="presentation?'退出全屏':'全屏演示'" @click="project">
          <Minimize v-if="presentation"/><Maximize v-else/><span>{{presentation?'退出全屏':'全屏演示'}}</span>
        </button>
        <RouterLink v-if="!presentation && (current || !store.startBlock)" class="go" :to="next.href">
          <Plus v-if="!current"/>{{next.label}}<ArrowRight v-if="current"/>
        </RouterLink>
      </div>
    </div>

    <div v-if="presentation && unknown" class="notice">同步中断 · 仅展示最后一次取得的数据</div>
    <div v-if="!current && store.startBlock" class="notice">{{store.startBlock}}</div>
    <div v-if="run?.phase==='awaiting_review'" class="notice">{{reviewHint(run)}}</div>
    <div v-if="store.admin && store.pending.some(r=>r.allowed_actions.includes('approve')||r.allowed_actions.includes('publish')) && !presentation" class="todo">
      <FileLock2/>{{store.pending.length}} 项策略待处理
      <RouterLink to="/review">查看审批队列<ChevronRight/></RouterLink>
    </div>
    <section v-if="run" class="monitor-panel readings" aria-label="本次实验指标">
      <div v-for="m in metrics" :key="m.label">
        <i><component :is="m.icon"/></i>
        <div><small>{{m.label}}</small><strong>{{m.value ?? '—'}}<em>{{m.unit}}</em></strong></div>
      </div>
    </section>

    <section v-if="power && (!run?.task || run.task==='daily') && !['ett','kelmarsh'].includes(run?.dataset||'')" class="monitor-panel flow-panel">
      <div class="network-view">
        <div class="pane-title"><Network/><h3>数据流与权限</h3>
          <small v-if="revoked">采样与日志写权限已收回</small>
          <small v-else-if="run?.guard_epoch">策略代次 {{run.guard_epoch}}</small>
          <small v-else>{{badge}}</small>
        </div>
        <div class="pipeline">
          <div class="endpoint">
            <GridArt kind="meter" :selected="false"/>
            <b>模拟电表</b><small>Modbus TCP</small>
          </div>
          <template v-for="(r,i) in roles" :key="r.key">
            <div class="wire" aria-hidden="true">
              <i v-if="guarded && record(r.name)?.processed" :key="record(r.name)?.processed"></i>
            </div>
            <button type="button" :aria-pressed="selected===i" @click="selected=i">
              <GridArt :kind="r.key" :selected="selected===i"/>
              <b>{{r.name}}服务</b><small>{{record(r.name)?.processed ?? '—'}} / 96</small>
              <span v-if="record(r.name)?.denied"><ShieldBan/>拦截 {{record(r.name)?.denied}}</span>
            </button>
          </template>
          <div class="wire" aria-hidden="true"><i v-if="guarded && record('报告')?.processed" :key="record('报告')?.processed"></i></div>
          <div class="endpoint">
            <GridArt kind="report" :selected="false"/>
            <b>用电日报</b>
            <small :class="{done:run?.phase==='completed' && !offline}">{{run?.phase==='completed' && !offline ?'已生成':current && !unknown?'待完成':'—'}}</small>
          </div>
        </div>
      </div>
      <div class="inspection" aria-live="polite">
        <div class="pane-title"><h3>{{role.name}}服务</h3><small v-if="detail?.pid">PID {{detail.pid}}</small></div>
        <div class="permission-list">
          <small>{{role.key==='collector' && revoked?'末批后的权限':'策略规则'}}</small>
          <div v-for="r in rules" :key="r.rule_id||r.resource_id+r.action" :class="{withdrawn:revoked&&r.action==='write'&&role.key==='collector'}">
            <span>{{r.action==='read'?'读':revoked&&role.key==='collector'?'写已收回':'写'}}</span>
            <code>{{r.relative_path}}</code>
          </div>
          <small v-if="!rules.length">等待候选规则</small>
        </div>
        <div class="denial" v-if="detail?.denied"><XCircle/><div>已拒绝读取<code>{{detail.probe}}</code></div></div>
        <small v-else>{{current?'等待内核验证':'无拒绝记录'}}</small>
      </div>
    </section>

    <section v-else class="monitor-panel single">
      <div class="pane-title"><Network/><h3>{{run?scenario:'实验工作台'}}</h3></div>
      <p v-if="run">{{run.message || badge}}</p>
      <p v-else>选择实测数据回放，观察采集、分析、报告三个服务的读写权限。单采集实验可验证文件恢复。</p>
      <div class="single-summary" v-if="run">
        <span>候选权限 {{run.rules.length}} 条</span><span v-if="!power">快照恢复点 {{run.recovery?.points ?? '—'}}</span>
        <span v-if="!power">已补回 {{run.recovery?.replayed ?? '—'}} 条</span>
      </div>
      <RouterLink to="/history" v-else>实验记录<ChevronRight/></RouterLink>
    </section>

    <div class="monitor-bottom" v-if="run">
      <Chart :key="run.id" :run="run" monitor/>
      <section class="monitor-panel event-log">
        <div class="pane-title">
          <Clock3/><h3>实验动态</h3>
          <RouterLink v-if="!presentation" :to="viewRun">实验详情<ArrowUpRight/></RouterLink>
        </div>
        <div v-if="events.length" class="feed">
          <div v-for="(e,i) in events" :key="i" :class="{alert:/失败|驳回|中断/.test(e.action)}">
            <time :title="date(e.ts)">{{date(e.ts,true)}}</time>
            <div><b>{{feedLabel(e.action)}}</b><p :title="e.detail">{{e.detail}}</p></div>
          </div>
        </div>
        <div v-else class="empty">暂无实验动态</div>
      </section>
    </div>
  </div>
</template>
