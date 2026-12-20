<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {actions,confirmAction,roleNames,useSession,type Run} from './store'
const props=defineProps<{run:Run;permitted:string[]}>()
const emit=defineEmits<{consult:[]}>()
const store=useSession(), checked=ref<string[]>([]), selected=ref<string[]>([]), reason=ref('')
const operations=ref<Record<string,string>>({})
const initial=computed(()=>props.permitted.includes('submit'))
const editable=computed(()=>initial.value||props.permitted.includes('approve'))
const options=computed(()=>props.run.options||[])
const original=computed(()=>props.run.rules.map(r=>r.rule_id))
const local=computed(()=>props.run.local_ids??options.value.filter((r,i)=>r.required||props.run.local_review[i]?.decision==='grant').map(r=>r.rule_id))
const reference=(id:string)=>initial.value?options.value.find(r=>r.rule_id===id)?.action:props.run.rules.find(r=>r.rule_id===id)?.action
const value=(id:string)=>selected.value.includes(id)?operations.value[id]:'omit'
const differences=computed(()=>options.value.filter(r=>selected.value.includes(r.rule_id)!==(initial.value?local.value:original.value).includes(r.rule_id)||(selected.value.includes(r.rule_id)&&operations.value[r.rule_id]!==reference(r.rule_id))))
const reset=()=>{
  checked.value=[]
  selected.value=options.value.filter(r=>initial.value?r.required:original.value.includes(r.rule_id)).map(r=>r.rule_id)
  operations.value=Object.fromEntries(options.value.map(r=>[r.rule_id,initial.value?r.action:props.run.rules.find(x=>x.rule_id===r.rule_id)?.action||r.action]))
  reason.value=''
}
watch(()=>[props.run.id,props.run.phase,props.run.candidate_sha256,editable.value].join('/'),reset,{immediate:true})
watch(()=>props.run.advice?.ts,()=>{checked.value=[]})
const missing=computed(()=>options.value.filter(r=>r.required&&(!selected.value.includes(r.rule_id)||operations.value[r.rule_id]!==r.action)))
const overrides=computed(()=>options.value.filter(r=>selected.value.includes(r.rule_id)&&operations.value[r.rule_id]!==r.action))
const choose=(id:string,action:string)=>{
  const rule=options.value.find(r=>r.rule_id===id)
  if(!rule||!['omit','read','write'].includes(action))return
  selected.value=selected.value.filter(k=>k!==id).concat(action==='omit'?[]:[id])
  if(action!=='omit')operations.value[id]=action
  checked.value=checked.value.filter(k=>k!==id)
}
const needReason=computed(()=>missing.value.length>0||(initial.value&&!props.run.advice)||(!initial.value&&differences.value.length>0)||options.value.some(r=>selected.value.includes(r.rule_id)&&(!r.required||!props.run.basis?.counts[r.rule_id])))
const disabled=computed(()=>store.busy||!!store.syncError||!!props.run.standard_notice)
const risk={low:'低',medium:'中',high:'高'}
async function send(){
  const r=props.run, action=initial.value?'submit':'approve'
  const describe=(action?:string)=>action==='read'?'读取':action==='write'?'写入':'不授权'
  const changes=differences.value.map(x=>x.relative_path+' '+describe((initial.value?local.value:original.value).includes(x.rule_id)?reference(x.rule_id):undefined)+' → '+describe(value(x.rule_id))).join('、')
  const choice=[...selected.value],note=reason.value.trim()
  const approvedOperations=Object.fromEntries(choice.map(id=>[id,operations.value[id]]))
  if(!await confirmAction(actions[action], '确认 '+choice.length+' 项权限。'+(changes||'未调整权限')+'。'+(initial.value?'提交后由另一位管理员审核。':'通过后仍需发布。')))return
  if(disabled.value||r.id!==props.run.id||r.candidate_sha256!==props.run.candidate_sha256||!props.permitted.includes(action))return
  await store.mutate(async()=>{await store.execute(r,action,note,undefined,choice,undefined,approvedOperations)})
}
</script>
<template>
<div class="draft">
  <div class="row"><h3>{{initial?'权限学习与初审':editable?'权限终审':'权限方案'}} · {{selected.length}} 项</h3><RouterLink class="link" to="/standards">权限标准 {{run.standard?.version}}</RouterLink></div>
  <p>本次隔离试跑 · 仅统计已核实的正常访问，越权测试不计入授权依据。</p>
  <p v-if="run.submission_note" class="notice">运维员说明 · {{run.submission_note}}</p>
  <template v-if="initial && !store.admin">
    <button v-if="!run.advice" class="primary" :disabled="disabled" @click="emit('consult')">✦ DeepSeek 生成权限建议</button>
    <p v-if="!run.advice">模型不可用时，可直接核对本地结果并填写人工依据。</p>
    <p v-else style="color:#caaeff">✦ AI · {{run.advice.model}} · 已校验 {{run.advice.items.length}} 条建议，建议授予 {{run.advice.proposed_ids?.length??0}} 项 · {{run.advice.elapsed_ms}} ms · 不自动授权</p>
    <p v-if="run.advice?.missing_required?.length" class="notice">模型遗漏 {{run.advice.missing_required.length}} 个必要项，已按标准保留，请核实。</p>
    <RouterLink v-if="run.task && run.advice" class="link" :to="{path:'/evaluation',query:{id:run.id}}">对比本次 AI 评分 →</RouterLink>
  </template>
  <div class="table"><table>
    <thead><tr><th v-if="editable">核对</th><th>阶段与操作</th><th>访问证据与本地检查</th><th v-if="initial&&run.advice">✦ AI 建议</th><th v-else-if="!initial">运维申请</th><th>{{editable?'人工选择':'当前权限'}}</th></tr></thead>
    <tbody><tr v-for="(r,i) in options" :key="r.rule_id">
      <td v-if="editable"><input type="checkbox" :aria-label="'核对 '+r.rule_id" v-model="checked" :value="r.rule_id"></td>
      <td>{{roleNames[r.subject]||r.subject}} · {{r.stage==='init'?'初始化':'运行'}} · {{r.action==='read'?'读取':'写入'}}<br><code>{{r.relative_path}}</code><br><small>{{r.advice}}</small></td>
      <td>基准{{r.action==='read'?'读取':'写入'}} {{run.basis?.counts[r.rule_id]??0}} 次 · {{r.required?'必要':'可选'}}<br>
        <template v-if="run.local_review[i]"><span class="tag" :class="{amber:run.local_review[i].risk!=='low'}">{{risk[run.local_review[i].risk]}}风险</span> {{local.includes(r.rule_id)?'保留':'默认不选'}}<br><small>{{run.local_review[i].reason}}</small></template>
      </td>
      <td v-if="initial&&run.advice" class="wrap">
        <template v-if="run.advice.items.some(a=>a.id===i+1)">
          <strong style="color:#caaeff">{{run.advice.items.find(a=>a.id===i+1)?.decision==='grant'?'建议授予':'建议不授予'}}</strong>
          · {{risk[run.advice.items.find(a=>a.id===i+1)?.risk||'medium']}}风险<br>
          {{run.advice.items.find(a=>a.id===i+1)?.reason}}<br><small>{{run.advice.items.find(a=>a.id===i+1)?.suggestion}}</small>
          <button @click="choose(r.rule_id,run.advice.items.find(a=>a.id===i+1)?.decision==='grant'?r.action:'omit')">采纳建议</button>
        </template><span v-else>缺少有效建议，请人工核实</span>
      </td>
      <td v-else-if="!initial">{{(run.submitted_rules||run.rules).some(x=>x.rule_id===r.rule_id)?(run.submitted_rules||run.rules).find(x=>x.rule_id===r.rule_id)?.action==='read'?'申请读取':'申请写入':'未申请'}}</td>
      <td><select v-if="editable" :aria-label="'授权操作 '+r.rule_id" :value="value(r.rule_id)" :disabled="disabled" @change="choose(r.rule_id,($event.target as HTMLSelectElement).value)">
        <option value="read">授权读取</option>
        <option value="write">授权写入</option>
        <option value="omit">不授权</option>
      </select>
      <span v-else>{{value(r.rule_id)==='read'?'授权读取':value(r.rule_id)==='write'?'授权写入':'不授权'}}</span>
      <p v-if="selected.includes(r.rule_id)&&operations[r.rule_id]!==r.action" class="notice" role="status">人工调整为{{operations[r.rule_id]==='read'?'读取':'写入'}}，偏离基准{{r.action==='read'?'读取':'写入'}}。该新动作没有对应的本次试跑证据，左侧事件数和风险仅针对基准动作。</p></td>
    </tr></tbody>
  </table></div>
  <template v-if="editable">
    <p>左侧仅表示已核对。读取、写入和不授权均由人工选择；标准和 AI 建议作为参考。相对{{initial?'本地建议':'运维申请'}}调整 {{differences.length}} 项。</p>
    <p v-if="overrides.length" class="notice" role="status">{{overrides.length}} 项动作偏离参考标准，可能扩大访问范围。最终按人工批准的动作执行。</p>
    <p v-if="missing.length" class="notice" role="status">{{missing.length}} 项必要的基准动作已取消或替换，可能导致任务无法完成。两级审核确认后仍可发布，实际执行失败会如实记录。
      <br>{{missing.map(r=>r.relative_path+' · '+r.advice).join('；')}}</p>
    <textarea v-model="reason" rows="2" aria-label="本次审核说明" maxlength="500" :placeholder="(needReason?'必填':'选填')+' · 请说明业务需要或调整理由'"></textarea>
    <div class="row"><button @click="reset">重置选择</button>
    <button class="primary" :disabled="disabled||checked.length!==options.length||!checked.length||(needReason&&!reason.trim())||(initial&&!!store.startBlock)" @click="send">{{initial?'提交审核':'审核通过'}} · 已核对 {{checked.length}} / {{options.length}}</button></div>
  </template>
</div>
</template>
<style scoped>
textarea{width:100%;border-radius:8px;background:#071b32;color:#e4f2ff;border:1px solid #385579;padding:12px;margin-bottom:12px}
select{min-width:128px;width:100%}
td{min-width:92px;white-space:normal;line-height:1.7}td.wrap{min-width:200px;max-width:360px}
</style>
