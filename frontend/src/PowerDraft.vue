<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {actions,confirmAction,roleNames,useSession,type Run} from './store'
const props=defineProps<{run:Run;permitted:string[]}>()
const emit=defineEmits<{consult:[]}>()
const store=useSession(), checked=ref<string[]>([]), selected=ref<string[]>([]), reason=ref('')
const initial=computed(()=>props.permitted.includes('submit'))
const editable=computed(()=>initial.value||props.permitted.includes('approve'))
const options=computed(()=>props.run.options||[])
const original=computed(()=>props.run.rules.map(r=>r.rule_id))
const local=computed(()=>props.run.local_ids??options.value.filter((r,i)=>r.required||props.run.local_review[i]?.decision==='grant').map(r=>r.rule_id))
const differences=computed(()=>options.value.filter(r=>selected.value.includes(r.rule_id)!==(initial.value?local.value:original.value).includes(r.rule_id)))
const reset=()=>{
  checked.value=[]
  selected.value=options.value.filter(r=>initial.value?r.required:original.value.includes(r.rule_id)).map(r=>r.rule_id)
  reason.value=''
}
watch(()=>[props.run.id,props.run.phase,props.run.candidate_sha256,editable.value].join('/'),reset,{immediate:true})
watch(()=>props.run.advice?.ts,()=>{checked.value=[]})
const missing=computed(()=>options.value.filter(r=>r.required&&!selected.value.includes(r.rule_id)))
const choose=(id:string,action:string)=>{
  const rule=options.value.find(r=>r.rule_id===id)
  if(!rule||(action!=='omit'&&action!==rule.action))return
  selected.value=selected.value.filter(k=>k!==id).concat(action==='omit'?[]:[id])
  checked.value=checked.value.filter(k=>k!==id)
}
const needReason=computed(()=>missing.value.length>0||(initial.value&&!props.run.advice)||(!initial.value&&differences.value.length>0)||options.value.some(r=>selected.value.includes(r.rule_id)&&(!r.required||!props.run.basis?.counts[r.rule_id])))
const disabled=computed(()=>store.busy||!!store.syncError||!!props.run.standard_notice)
const risk={low:'低',medium:'中',high:'高'}
async function send(){
  const r=props.run, action=initial.value?'submit':'approve'
  const changes=differences.value.map(x=>(selected.value.includes(x.rule_id)?'增加':'取消')+' '+x.relative_path).join('、')
  const choice=[...selected.value],note=reason.value.trim()
  if(!await confirmAction(actions[action], '确认 '+choice.length+' 项权限。'+(changes||'未调整权限')+'。'+(initial.value?'提交后由另一位管理员审核。':'通过后仍需发布。')))return
  if(disabled.value||r.id!==props.run.id||r.candidate_sha256!==props.run.candidate_sha256||!props.permitted.includes(action))return
  await store.mutate(async()=>{await store.execute(r,action,note,undefined,choice)})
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
  </template>
  <div class="table"><table>
    <thead><tr><th v-if="editable">核对</th><th>阶段与操作</th><th>访问证据与本地检查</th><th v-if="initial&&run.advice">✦ AI 建议</th><th v-else-if="!initial">运维申请</th><th>{{editable?'人工选择':'当前权限'}}</th></tr></thead>
    <tbody><tr v-for="(r,i) in options" :key="r.rule_id">
      <td v-if="editable"><input type="checkbox" :aria-label="'核对 '+r.rule_id" v-model="checked" :value="r.rule_id"></td>
      <td>{{roleNames[r.subject]||r.subject}} · {{r.stage==='init'?'初始化':'运行'}} · {{r.action==='read'?'读取':'写入'}}<br><code>{{r.relative_path}}</code><br><small>{{r.advice}}</small></td>
      <td>{{run.basis?.counts[r.rule_id]??0}} 次 · {{r.required?'必要':'可选'}}<br>
        <template v-if="run.local_review[i]"><span class="tag" :class="{amber:run.local_review[i].risk!=='low'}">{{risk[run.local_review[i].risk]}}风险</span> {{local.includes(r.rule_id)?'保留':'默认不选'}}<br><small>{{run.local_review[i].reason}}</small></template>
      </td>
      <td v-if="initial&&run.advice" class="wrap">
        <template v-if="run.advice.items.some(a=>a.id===i+1)">
          <strong style="color:#caaeff">{{run.advice.items.find(a=>a.id===i+1)?.decision==='grant'?'建议授予':'建议不授予'}}</strong>
          · {{risk[run.advice.items.find(a=>a.id===i+1)?.risk||'medium']}}风险<br>
          {{run.advice.items.find(a=>a.id===i+1)?.reason}}<br><small>{{run.advice.items.find(a=>a.id===i+1)?.suggestion}}</small>
          <button @click="selected=selected.filter(id=>id!==r.rule_id).concat(run.advice.items.find(a=>a.id===i+1)?.decision==='grant'?[r.rule_id]:[]); checked=checked.filter(id=>id!==r.rule_id)">采纳建议</button>
        </template><span v-else>缺少有效建议，请人工核实</span>
      </td>
      <td v-else-if="!initial">{{(run.submitted_rules||run.rules).some(x=>x.rule_id===r.rule_id)?'申请':'未申请'}}</td>
      <td><select v-if="editable" :aria-label="'授权操作 '+r.rule_id" :value="selected.includes(r.rule_id)?r.action:'omit'" :disabled="disabled" @change="choose(r.rule_id,($event.target as HTMLSelectElement).value)">
        <option value="read" :disabled="r.action!=='read'">授权读取{{r.action!=='read'?'（超出标准）':''}}</option>
        <option value="write" :disabled="r.action!=='write'">授权写入{{r.action!=='write'?'（超出标准）':''}}</option>
        <option value="omit">不授权</option>
      </select>
      <span v-else>{{selected.includes(r.rule_id)?r.action==='read'?'授权读取':'授权写入':'不授权'}}</span></td>
    </tr></tbody>
  </table></div>
  <template v-if="editable">
    <p>左侧仅表示已核对。右侧可选择授权读取、授权写入或不授权；超出当前标准的动作不可选，AI 风险等级不会锁定人工操作。相对{{initial?'本地建议':'运维申请'}}调整 {{differences.length}} 项。</p>
    <p v-if="missing.length" class="notice" role="status">已取消 {{missing.length}} 项必要权限，可能导致任务无法完成。可说明原因后提交给管理员复核，发布前必须补齐。
      <br>{{missing.map(r=>r.relative_path+' · '+r.advice).join('；')}}</p>
    <textarea v-model="reason" rows="2" aria-label="本次审核说明" maxlength="500" :placeholder="(needReason?'必填':'选填')+' · 请说明业务需要或调整理由'"></textarea>
    <div class="row"><button @click="reset">重置选择</button>
    <button class="primary" :disabled="disabled||(!initial&&missing.length>0)||checked.length!==options.length||!checked.length||(needReason&&!reason.trim())||(initial&&!!store.startBlock)" @click="send">{{initial?'提交审核':'审核通过'}} · 已核对 {{checked.length}} / {{options.length}}</button></div>
  </template>
</div>
</template>
<style scoped>
textarea{width:100%;border-radius:8px;background:#071b32;color:#e4f2ff;border:1px solid #385579;padding:12px;margin-bottom:12px}
select{min-width:128px;width:100%}
td{min-width:92px;white-space:normal;line-height:1.7}td.wrap{min-width:200px;max-width:360px}
</style>
