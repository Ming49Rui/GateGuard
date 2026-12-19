<script setup lang="ts">
import {ref,computed,onMounted} from 'vue'
import {useSession,tasks,roleNames,date,confirmAction,type Option,type Task} from './store'
import {ElMessage} from './elements'
type Grade='required'|'optional'|'deny'
type Standard={version:string;tasks:Record<Task,{rule_id:string;grade:Grade;basis:string}[]>}
type Data={active:Standard;versions:{version:string;actor:string;reason:string;created_at:string;standard:Standard}[];catalog:Option[]}
type Preview={tested:number;version:string;changes:string[]}
const store=useSession(),data=ref<Data>(),version=ref(''),task=ref<Task>('daily'),reason=ref('')
const draft=ref<Standard>(),preview=ref<Preview>(),busy=ref(false)
const labels={required:'必要',optional:'可选',deny:'禁止'}
const standard=computed(()=>data.value?.versions.find(v=>v.version===version.value))
const rows=computed(()=>standard.value?.standard.tasks[task.value].map(r=>({...r,info:data.value?.catalog.find(c=>c.rule_id===r.rule_id)})))
async function load(){
  data.value=await store.api<Data>('standards')
  version.value=data.value.active.version
  draft.value=preview.value=undefined
  reason.value=''
}
onMounted(()=>load().catch(()=>{}))
function download(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(standard.value?.standard,null,2)],{type:'application/json'}))
  const a=document.createElement('a')
  a.href=url
  a.download='power-'+version.value+'.json'
  a.click()
  URL.revokeObjectURL(url)
}
async function read(e:Event){
  const input=e.target as HTMLInputElement,file=input.files?.[0]
  if(!file)return
  draft.value=preview.value=undefined
  input.value=''
  busy.value=true
  try{
    if(file.size>15000)throw Error()
    draft.value=JSON.parse(await file.text())
  }catch{ElMessage.error('请导入有效的 JSON 标准文件，最大 15 KB。')}
  finally{busy.value=false}
}
async function run(publish=false){
  if(!draft.value||!data.value)return
  busy.value=true
  try{
    if(publish&&!await confirmAction('发布权限标准','确认发布版本 '+draft.value.version+'？受影响的未发布实验需重新试跑。'))return
    preview.value=await store.api<Preview>('standards',{standard:draft.value,reason:reason.value.trim(),publish,base:data.value.active.version})
    if(publish){ElMessage.success('已发布新版本');await load();await store.refresh()}
  }catch{preview.value=undefined}
  finally{busy.value=false}
}
</script>
<template>
<article v-if="data">
  <div class="row"><h3>任务权限表 · 生效版本 {{data.active.version}}</h3>
    <select v-model="version" aria-label="标准版本"><option v-for="v in data.versions" :key="v.version" :value="v.version">{{v.version}} · {{date(v.created_at)}}</option></select>
  </div>
  <p>{{standard?.actor}} · {{standard?.reason}} · 未列入当前任务的资源不得授权。</p>
  <div class="controls"><button v-for="(name,key) in tasks" :key="key" :class="{primary:task===key}" @click="task=key">{{name}}</button></div>
  <div class="table"><table>
    <thead><tr><th>服务 / 阶段</th><th>文件</th><th>操作</th><th>权限等级</th><th>制定依据</th></tr></thead>
    <tbody><tr v-for="r in rows" :key="r.rule_id">
      <td>{{roleNames[r.info?.subject||'']||r.info?.subject}} · {{r.info?.stage==='init'?'启动':'运行'}}</td>
      <td><code>{{r.info?.relative_path}}</code><br><small>{{r.rule_id}}</small></td>
      <td>{{r.info?.action==='read'?'读取':'写入'}}</td>
      <td><span class="tag" :class="{red:r.grade==='deny',green:r.grade==='required',amber:r.grade==='optional'}">{{labels[r.grade]}}</span></td>
      <td class="wrap">{{r.basis}}</td>
    </tr></tbody>
  </table></div>
  <button @click="download">导出所选版本</button>
</article>
<article v-else><button @click="load">重新获取标准</button></article>
<article v-if="data&&store.admin">
  <h3>导入并验证标准</h3>
  <p>导出当前版本或历史版本，修改版本号后重新导入。先核对下列规则差异，再填写原因并发布。预检只验证规则，不运行内核实验。</p>
  <div class="controls">
    <input type="file" accept=".json" aria-label="导入标准" :disabled="busy" @change="read">
    <button :disabled="!draft||busy" @click="run()">测试并预览差异</button>
  </div>
  <template v-if="preview">
    <p>版本 {{preview.version}} · 已通过 {{preview.tested}} 项检查 · {{preview.changes.length}} 处规则变化</p>
    <p v-for="s in preview.changes" :key="s">{{s}}</p>
    <div class="controls"><input v-model="reason" aria-label="修改原因" placeholder="填写修改原因" maxlength="500"><button class="primary" :disabled="!reason.trim()||busy" @click="run(true)">发布新标准</button></div>
  </template>
</article>
</template>
