<script setup lang="ts">
import {ref} from 'vue'
import {useRouter} from 'vue-router'
import {Database, CheckCircle2, Activity, ClipboardList, ScanSearch} from 'lucide-vue-next'
import {useSession,confirmAction,tasks,datasets,type Task} from './store'
const store=useSession(), router=useRouter()
const dataset=ref('uci235'),task=ref<Task>('daily')
const sources=[
  ['uci235','法国居民用电 · 96 条','2006-12-17 · 15 分钟均值'],
  ['synthetic','模拟双电表 · 96 条','含 8 条缺测与 5 条无效读数'],
  ['ett','ETTm1 · 96 条','2016-07-01 · 油温与负荷'],
  ['kelmarsh','1 号风机 · 90 条','2020-01-01 · 功率与风速'],
]
const modes=[
  {id:'collect',icon:Activity,desc:'单独运行采集程序，验证最少需要哪些权限。'},
  {id:'daily',icon:ClipboardList,desc:'采集、分析、报告分工处理，验证服务之间的访问边界。'},
  {id:'diagnose',icon:ScanSearch,desc:'只授权诊断进程读取指定时间片，完成后验证访问已被拒绝。'}
] as const
async function start(){
  const choice={dataset:dataset.value,task:task.value}
  if(!await confirmAction('新建实验',datasets[choice.dataset]+' · '+tasks[choice.task]+'。本次重新隔离试跑，核对权限并审批后正式执行。'))return
  if(store.startBlock||store.syncError)return
  await store.mutate(async()=>{
    const r=await store.execute(undefined,'start','',undefined,undefined,choice)
    router.replace('/experiment/'+r.id)
  })
}
</script>
<template>
<article>
  <h3>01 · 选择数据集</h3>
  <div class="choices">
    <button v-for="[id,info,period] in sources" :key="id" :aria-pressed="dataset===id" @click="dataset=id">
      <component :is="dataset===id?CheckCircle2:Database"/><strong>{{datasets[id]}}</strong>
      <span>{{info}}</span><small>{{period}}</small>
    </button>
  </div>
  <p v-if="['ett','kelmarsh'].includes(dataset)" class="notice">请确认实验机已导入对应的公开回放样本。未提供数据时不会替换为模拟读数。</p>
  <h3>02 · 选择实验类型</h3>
  <div class="choices">
    <button v-for="m in modes" :key="m.id" :aria-pressed="task===m.id" @click="task=m.id">
      <component :is="m.icon"/><strong>{{tasks[m.id]}}</strong><span>{{m.desc}}</span>
    </button>
  </div>
  <div class="row"><small>每次独立采集 · 不自动调用大模型</small><button class="primary" :disabled="store.busy||!!store.syncError" @click="start">开始实验 · {{tasks[task]}}</button></div>
</article>
</template>
<style scoped>
.choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(205px,100%),1fr));gap:14px;margin:18px 0 28px}
.choices button{display:grid;gap:8px;text-align:left;align-content:start;justify-content:stretch;padding:18px;white-space:normal;height:auto;line-height:1.6;border:1px solid #2d5074;background:#0b2038;border-radius:12px}
.choices button[aria-pressed=true]{border-color:#49def7;background:linear-gradient(135deg,#114363,#102d52);box-shadow:inset 0 0 18px #2acfff15}
.choices svg{color:#54d7fc}.choices strong{font-size:18px}.choices span{font-size:14px;color:#c1d8ef}
</style>
