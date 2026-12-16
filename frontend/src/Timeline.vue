<script setup lang="ts">
import { actions, phases, date, type Run } from './store'
defineProps<{run?: Run}>()
</script>
<template>
  <article>
    <div class="row"><h3>实验动态</h3><small>最近更新优先</small></div>
    <div class="timeline" v-if="run?.events.length">
      <div v-for="(e,i) in [...run.events].reverse()" :key="i">
        <strong>{{actions[e.action]||phases[e.action]||e.action}}</strong>
        <small :title="date(e.ts)">{{date(e.ts,true)}}</small>
        <p>{{e.detail}}</p>
      </div>
    </div>
    <div v-else class="empty">暂无实验动态</div>
  </article>
</template>
