<script setup lang="ts">
import { computed } from 'vue'
import { ShieldCheck, Layers3, ClipboardList, CheckCheck, ArrowUpRight, Cpu } from 'lucide-vue-next'
import { useSession, phases } from './store'
import GridArt from './GridArt.vue'
import Runs from './Runs.vue'
import Chart from './Chart.vue'
import Timeline from './Timeline.vue'
const store = useSession()
const latest = computed(()=>store.active||store.runs[0])
const metrics = computed(()=>[
  [Layers3,store.admin?'全部实验':'服务实验',store.runs.length],
  [ClipboardList,store.admin?'待审核':'待提交',store.runs.filter(r=>r.phase===(store.admin?'awaiting_review':'awaiting_submit')).length],
  [store.admin?ShieldCheck:Cpu,store.admin?'待发布':'已授权服务',store.admin?store.pending.filter(r=>r.phase==='awaiting_publish').length:store.user!.services.length],
  [CheckCheck,'已完成实验',store.runs.filter(r=>r.phase==='completed').length],
] as const)
</script>
<template>
  <section class="hero">
    <GridArt/>
    <small>GATEGUARD　 /　 {{store.admin?'ADMIN':'WORKSPACE'}}</small>
    <h1>{{store.admin?'安全管理概览':'欢迎回来，'+store.user!.username}}</h1>
    <p>{{store.mode==='offline'?'离线验证模式，模拟发布后结束，不启用内核保护。':'已连接 Linux 实验环境，支持公开电表实测数据回放和合成数据实验。'}}</p>
    <RouterLink class="btn" :to="store.admin && store.pending.length ? '/review':'/experiment'">{{store.admin&&store.pending.length?'处理待办':'进入实验控制台'}}<ArrowUpRight/></RouterLink>
  </section>
  <section class="metrics">
    <article v-for="[icon,name,count] in metrics" :key="name"><div><small>{{name}}</small><strong>{{store.synced?count:'—'}}</strong></div><component :is="icon"/></article>
  </section>
  <Runs preview/>
  <div v-if="latest" class="row"><h3>{{store.active?'当前':'最近'}}实验 · {{phases[latest.phase] || latest.phase}}</h3><small>{{latest.id}}</small></div>
  <section class="split" v-if="latest"><Chart :run="latest"/><Timeline :run="latest"/></section>
</template>
