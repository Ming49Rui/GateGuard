<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ChevronRight, Inbox } from 'lucide-vue-next'
import { datasetName, tasks, date, phases, modeName, useSession, reviewHint } from './store'
const props = defineProps<{preview?:boolean}>()
const store = useSession(), route = useRoute()
const review = computed(()=>route.path==='/review'||(props.preview&&store.admin&&store.pending.length>0))
const rows = computed(()=>review.value?store.pending:store.runs)
const keyword=ref(''), phase=ref(''), reviewer=ref(''), applicant=ref(''), selected=ref('')
const applicants=computed(()=>[...new Set(rows.value.map(r=>r.applicant))])
const chosen=computed(()=>filtered.value.find(r=>r.id===selected.value))
const reviewers=computed(()=>[...new Set(rows.value.map(r=>r.reviewer).filter(Boolean))])
const filtered=computed(()=>props.preview?rows.value.slice(0,4):rows.value.filter(r=>
  (!applicant.value||r.applicant===applicant.value) && (!reviewer.value||r.reviewer===reviewer.value) && (!phase.value||r.phase===phase.value) && [r.id,r.applicant,r.reviewer].join(' ').toLowerCase().includes(keyword.value.trim().toLowerCase())
))
</script>
<template>
  <article>
    <div class="row">
      <h3>{{review?'实验审批队列':preview?'最近实验':'全部实验'}} · {{filtered.length}}</h3>
      <RouterLink v-if="preview" :to="review?'/review':'/history'" class="link">查看全部<ChevronRight/></RouterLink>
      <div v-else class="controls">
        <input aria-label="搜索实验" type="search" placeholder="实验编号、申请人或审核人" v-model="keyword">
        <select v-model="applicant" aria-label="申请人筛选"><option value="">全部运维员</option><option v-for="name in applicants" :key="name">{{name}}</option></select>
        <select v-if="!review" v-model="reviewer" aria-label="审核人筛选"><option value="">全部审核人</option><option v-for="name in reviewers" :key="name">{{name}}</option></select>
        <select v-model="phase" aria-label="阶段筛选"><option value="">全部阶段</option><option v-for="key in new Set(rows.map(r=>r.phase))" :key="key" :value="key">{{phases[key]||key}}</option></select>
      </div>
    </div>
    <div v-if="review&&!preview" class="review-selection">
      <p>选择一个实验后审核。每条申请独立保存，正式实验按运行资源顺序执行。</p>
      <div v-if="chosen" class="row">
        <span>已选 · <code>{{chosen.id}}</code> · {{chosen.applicant}} · {{datasetName(chosen)}} · {{chosen.task?tasks[chosen.task]:''}}</span>
        <RouterLink class="primary review-open" :to="'/experiment/'+encodeURIComponent(chosen.id)">{{chosen.allowed_actions.includes('approve')?'审核选中实验':chosen.allowed_actions.includes('publish')?'发布选中实验':'查看选中实验'}}</RouterLink>
      </div>
      <span v-else>请在下方列表选择需要处理的实验。</span>
    </div>
    <div v-if="store.active?.phase==='awaiting_review' && filtered.includes(store.active)" class="notice">{{reviewHint(store.active)}}</div>
    <div class="table" v-if="filtered.length"><table>
      <thead><tr><th v-if="review&&!preview">选择</th><th>实验编号</th><th>运行环境</th><th>申请人</th><th>当前阶段</th><th>审核人</th><th>最近更新</th><th>操作</th></tr></thead>
      <tbody><tr v-for="r in filtered" :key="r.id" :class="{selected:review&&r.id===selected}">
        <td v-if="review&&!preview"><input type="radio" name="review-experiment" v-model="selected" :value="r.id" :aria-label="'选择实验 '+r.id"></td>
        <td><span v-if="r.id===store.active?.id" class="tag green">当前</span> <code>{{r.id}}</code></td><td>{{datasetName(r)}} {{r.task?tasks[r.task]:''}} · {{modeName(r.mode)}}</td><td>{{r.applicant}}</td>
        <td><span class="tag" :class="{green:r.phase==='completed',red:['failed','interrupted','rejected'].includes(r.phase),amber:r.phase.startsWith('awaiting')}">{{phases[r.phase]||r.phase}}</span></td>
        <td>{{r.phase==='awaiting_review' ? (r.eligible_reviewers?.length?'可审核 · '+r.eligible_reviewers.join('、'):'暂无可审核账号') : r.reviewer||'—'}}</td><td>{{date(r.updated_at)}}</td>
        <td><RouterLink class="link" :to="'/experiment/'+encodeURIComponent(r.id)">{{review&&r.allowed_actions.includes('approve')?'去审核':review&&r.allowed_actions.includes('publish')?'去发布':'查看详情'}}</RouterLink></td>
      </tr></tbody>
    </table></div>
    <div class="empty" v-else><Inbox/>{{!store.synced?'等待同步':keyword||phase||applicant||reviewer?'没有符合条件的实验':review?'暂无实验审批队列':'暂无实验记录'}}</div>
  </article>
</template>

<style scoped>
.review-selection{padding:14px 18px;border:1px solid #33516e;border-radius:12px;margin:12px 0 20px}
.review-open{display:inline-block;padding:8px 14px;border-radius:8px;background:#087de2;color:white}
tr.selected{background:#153958}
</style>
