<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { datasets, tasks, roleNames, phases, useSession, type Task } from './store'

type Score={points:number;approval:number;process:number;total:number;grants:number;extra:number;missing:number;edits:number;rates:(number|null)[]}
type Row={human:string|null;key:string;role:string;stage:string;file:string;action:string;required:boolean;count:number;local:boolean;raw:string|null;checked:string|null;reason:string|null}
type Report={scripted:boolean;human:Score|null;id:string;task:Task;dataset:string;phase:string;version:string;ts:string|null;model:string|null;elapsed_ms:number|null;tokens:number|null;skill_version:string;returned:number|null;valid:number;local:Score;raw:Score|null;checked:Score;rows:Row[]}
type Results={reports:Report[];examples:Report[]}
const store=useSession(), route=useRoute()
const data=ref<Results>(), error=ref(''), sample=ref(false), id=ref(''), diff=ref(false)
const metrics=[{i:0,name:'权限最小化'},{i:1,name:'必要权限完整性'},{i:3,name:'无需修改比例'}]
const reports=computed(()=>data.value?.reports??[])
const list=computed(()=>sample.value?data.value?.examples??[]:reports.value)
const run=computed(()=>list.value.find(r=>r.id===id.value))
const mode=computed(()=>run.value?.raw?'raw':'checked')
const ai=computed(()=>run.value?.[mode.value])
const humanName=(r:Report)=>r.scripted||r.phase==='example'?'模拟终审':'人工终审'
const changes=computed(()=>run.value?.rows.filter(r=>r.raw!==r.checked).length??0)
const choice=(value:string|null)=>value==='grant'?'授予':value==='omit'?'不授予':'无有效建议'
const series=computed(()=>[
  {name:'本地学习',score:run.value?.local,color:'#75abff'},
  {name:'AI 辅助',score:ai.value,color:'#48dfc3'},
  {name:run.value?humanName(run.value):'人工终审',score:run.value?.human,color:'#ffc579'},
])
const manualDiff=(r:Row)=>r.human!==null&&r.human!==(r.required?r.action:'omit')
const rows=computed(()=>run.value?.rows.filter(r=>!diff.value||r.local!==(r[mode.value]==='grant')||r.local!==r.required||manualDiff(r)||(run.value?.raw&&r.raw!==r.checked)))
const history=computed(()=>reports.value.filter(r=>r.phase!=='awaiting_submit'&&r.raw))
const mean=(key:'local'|'checked'|'raw')=>(history.value.reduce((n,r)=>n+r[key]!.process,0)/history.value.length).toFixed(1)
const signed=(v:number)=>(v>0?'+':'')+v.toFixed(1)
const pct=(x:number|null)=>x===null?'不适用':Number((100*x).toFixed(1))+'%'
const name=(r:Report)=>[datasets[r.dataset],tasks[r.task],r.ts?new Date(r.ts).toLocaleString('zh-CN'):'示例'].join(' · ')
function select(r?:Report){
  id.value=r?.id??''
  diff.value=false
}
function openHistory(r:Report){
  id.value=r.id
  diff.value=false
  document.querySelector('.evaluation')?.scrollIntoView()
}
function switchSource(value:boolean){
  sample.value=value
  select(list.value[0])
}
async function load(){
  error.value=''
  try{
    data.value=await store.api<Results>('evaluations')
    const target=reports.value.find(r=>r.id===route.query.id)
    switchSource(!reports.value.length&&!route.query.id)
    if(target) select(target)
    else if(route.query.id) {select();error.value='该实验暂无可查看的评估，审批期间隐藏 AI 建议。'}
  }catch(e){data.value=undefined;error.value=(e as Error).message}
}
onMounted(load)
</script>

<template>
<section class="evaluation">
  <div class="tools">
    <div class="tabs">
      <button :aria-pressed="!sample" @click="switchSource(false)">实验记录 · {{reports.length}}</button>
      <button :aria-pressed="sample" @click="switchSource(true)">离线示例</button>
    </div>
    <select v-if="list.length" aria-label="选择评估实验" :value="id" @change="select(list.find(r=>r.id===($event.target as HTMLSelectElement).value))">
      <option v-for="r in list" :value="r.id" :key="r.id">{{name(r)}}</option>
    </select>
    <button class="link" @click="load">刷新记录</button>
  </div>
  <p v-if="error" class="notice">{{error}}</p>
  <p v-else-if="!data">正在读取评估记录…</p>
  <article v-else-if="!run"><h3>暂无可对比的实验</h3><p>完成一次包含 V2 模型建议的试跑后可查看评估。审核期间隐藏建议，实验结束后恢复展示。</p><button class="link" @click="switchSource(true)">查看离线示例 →</button></article>
  <template v-if="run && ai">
    <div v-if="sample" class="demo">离线示例 · 模拟数据，未调用模型，不计入历史统计。切换任务可查看得分提高、持平和下降的情况。</div>
    <article>
      <div class="tools">
        <h3>{{datasets[run.dataset]}} · {{tasks[run.task]}}</h3>
        <span class="tag">{{sample?'模拟':phases[run.phase]}} · 标准 {{run.version}}</span>
        <span class="tag">流程评分 V2</span>
      </div>
      <p>权限质量占 90 分，终审通过另加 10 分。只有终审通过且权限与参考完全一致，流程总分才能达到 100 分。</p>
      <p v-if="run.scripted" class="demo">本次由脚本按预设参考表模拟两级审批，终审结果仅作流程演示。</p>
      <p v-if="!run.raw">历史记录缺少原始建议，AI 栏采用校验后的方案。</p>
      <div class="stats">
        <div v-for="s in series" :key="s.name" :style="{'--ink':s.color}">
          <b>{{s.name}} · 流程分</b>
          <template v-if="s.score">
            <strong>{{s.score.process.toFixed(1)}} <small>/ 100</small></strong>
            <div class="parts">权限 {{s.score.points.toFixed(1)}} + 终审 {{s.score.approval}}</div>
            <span>冗余 {{s.score.extra}} 项 · 遗漏 {{s.score.missing}} 项 · 需改 {{s.score.edits}} 项</span>
          </template>
          <strong v-else>暂无</strong>
        </div>
      </div>
      <div class="tools">
        <h3>权限质量对比</h3>
        <span class="legend" v-for="s in series" :key="s.name" :style="{'--ink':s.color}">{{s.name}}</span>
      </div>
      <div class="plot">
        <div v-for="n in [0,25,50,75,100]" :key="n" class="tick" :style="{bottom:n+'%'}"><span>{{n}}%</span></div>
        <div class="group" v-for="m in metrics" :key="m.i">
          <div class="column" v-for="s in series" :key="s.name" :style="{'--ink':s.color,height:s.score?pct(s.score.rates[m.i]):'0'}">
            <span>{{s.score?pct(s.score.rates[m.i]):'—'}}</span>
          </div>
          <b>{{m.name}}</b>
        </div>
      </div>
      <div class="verdict">同口径质量分（百分制） · 本地 {{run.local.total.toFixed(1)}}　AI {{ai.total.toFixed(1)}}　{{humanName(run)}} {{run.human?.total.toFixed(1)??'暂无'}}　｜　AI 较本地 {{signed(ai.total-run.local.total)}} 分</div>
      <p v-if="ai.missing||run.local.missing||run.human?.missing" class="warn">必要权限遗漏 · 本地 {{run.local.missing}} 项，AI {{ai.missing}} 项，终审 {{run.human?.missing??'—'}} 项。缺少必要权限可能导致业务失败。</p>
      <p>高风险识别（20 分）未计入。当前没有预先标注的高风险样本，无法计算识别率。其余三项折算成百分制质量分，再乘以 0.9 计入流程分。</p>
      <details><summary>查看评分规则与适用范围</summary>
        <p>固定配置回放 · 质量评分 V1。按实验当时的标准核对，必要项应授予，采集期间可选的配置重读视为冗余。人工栏采用管理员终审通过的读写选择，可能参考过 AI 建议。读写选反计一次修改。模型已获得标准提示，分数衡量建议与参考方案的一致性。</p>
        <p>最小化 35 分 × 合理授权占比（未授权时为 0）＋ 完整性 35 分 × 必要项覆盖率 ＋ 风险识别 20 分 × 预标高风险项识别率 ＋ 免修改 10 分 × 与参考一致的项数占比。当前无预标高风险样本，按 80 分折算为百分制。</p>
        <p>原始选择仅统计编号可匹配且无重复的明确决定，未返回或无法识别的项按未授予计。校验后只使用通过本地检查的建议。预计修改量是与参考不同的项数，不代表实际点击次数。评分不代表 Linux 运行验收。</p>
      </details>
    </article>
    <article>
      <div class="row"><h3>权限逐项核对</h3><label><input type="checkbox" v-model="diff"> 只看差异</label></div>
      <p v-if="run.raw" class="checknote">本地校验{{changes?'改变了 '+changes+' 项建议，见下方标记':'未改变 AI 的授权选择'}}。AI 得分按模型原始建议计算。</p>
      <p>同一次试跑 · {{run.rows.length}} 项权限 · {{run.skill_version}} · {{run.model??'模拟建议'}} · {{run.elapsed_ms===null?'—':run.elapsed_ms+' ms'}} · {{run.tokens??'—'}} Token · 校验通过 {{run.valid}} / {{run.returned??'未知'}} 条</p>
      <div class="table"><table>
        <thead><tr><th>服务与文件</th><th>访问次数</th><th>本地</th><th>AI 原始建议</th><th>本地校验后</th><th>{{humanName(run)}}</th><th>参考标准</th><th>校验后说明</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.key">
            <td>{{r.stage==='init'?'启动':roleNames[r.role]}} · {{r.action==='read'?'读取':'写入'}}<br><small>{{r.file}}</small></td>
            <td>{{r.count}}</td><td>{{r.local?'授予':'不授予'}}</td>
            <td>{{run.raw?choice(r.raw):'未记录'}}</td>
            <td><span class="tag" :class="{'amber':run.raw&&r.raw!==r.checked,'green':r.local!==r.required&&(r.checked==='grant')===r.required}">{{choice(r.checked)}}{{run.raw&&r.raw!==r.checked?' · 有变化':''}}</span></td>
            <td :class="{different:manualDiff(r)}">{{r.human===null?'—':r.human==='omit'?'不授予':r.human==='read'?'读取':'写入'}}</td>
            <td>{{r.required?'授予':'不授予'}}</td><td class="explain">{{r.reason??(r.raw?'未通过校验':'未提供有效建议')}}</td>
          </tr>
          <tr v-if="!rows?.length"><td colspan="8">当前方案与参考一致，未发现差异。</td></tr>
        </tbody>
      </table></div>
    </article>
    <article v-if="!sample">
      <h3>历史流程评分 · V2</h3>
      <p v-if="history.length">已结束且有对应建议的 {{history.length}} 次实验 · 本地平均 {{mean('local')}} 分 · AI 原始建议平均 {{mean('raw')}} 分</p>
      <p v-else>暂无已结束的对应实验。</p>
      <div v-if="history.length" class="table"><table>
        <thead><tr><th>实验</th><th>状态</th><th>本地</th><th>AI 原始建议</th><th>终审方案</th><th>AI 较本地</th></tr></thead>
        <tbody><tr v-for="r in history" :key="r.id"><td><button class="link" @click="openHistory(r)">{{name(r)}}</button></td><td>{{phases[r.phase]}}</td><td>{{r.local.process}}</td><td>{{r.raw?.process}}</td><td>{{r.scripted?'模拟 · ':''}}{{r.human?.process??'—'}}</td><td>{{signed(r.raw!.process-r.local.process)}}</td></tr></tbody>
      </table></div>
    </article>
  </template>
</section>
</template>
<style scoped>
.evaluation,.evaluation article{display:grid;gap:18px;min-width:0;grid-template-columns:100%}
.evaluation article>*{margin-top:0}
.tools,.tabs,.legend{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.tools select{max-width:100%;flex:1;min-width:min(260px,100%)}
.tabs{background:#081a30;padding:4px;border-radius:10px;gap:4px;margin-right:auto}
.parts{color:#e0edff;margin-bottom:6px}
.checknote{color:#82decc}
.tabs button{padding:8px 12px;color:#acc3de;border-radius:7px}
.tabs button[aria-pressed=true]{background:#1b4470;color:#ddf8ff}
.demo,.warn{color:#ffd090;background:#392e24;padding:12px 16px;border-radius:9px;line-height:1.6}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.stats>div{background:#091c32;border:1px solid #203c58;border-top:3px solid var(--ink);padding:15px 20px;border-radius:10px;color:#a9bfd9}
.stats strong{display:block;color:var(--ink);font-size:clamp(24px,2.4vw,36px);margin:5px 0}
.stats small{font-size:14px;font-weight:400}
.legend{gap:7px}
.legend:before{content:'';background:var(--ink);height:10px;width:10px;border-radius:2px}
.plot{position:relative;display:flex;height:162px;margin:17px 4px 34px 46px}
.tick{position:absolute;width:100%;border-top:1px dashed #32506f}
.tick span{position:absolute;right:101%;transform:translateY(-55%);color:#9eb4cd;font-size:12px}
.group{position:relative;display:flex;flex:1;align-items:flex-end;justify-content:center;gap:clamp(12px,1.6vw,38px)}
.group b{position:absolute;top:calc(100% + 9px);font-weight:500}
.column{width:21%;max-width:54px;position:relative;border-radius:5px 5px 0 0;background:linear-gradient(var(--ink),color-mix(in srgb,var(--ink) 60%,#102140))}
.column span{position:absolute;bottom:calc(100% + 4px);left:50%;transform:translateX(-50%);color:var(--ink);font-size:13px;font-weight:600}
.verdict{background:#0b3043;color:#83efdb;padding:12px 16px;border-radius:8px;font-weight:600}
td.different{color:#ffc579}
summary{color:var(--blue);cursor:pointer}
p,small{color:#a7bfd9;line-height:1.7}
details p{margin-top:8px}
.table{overflow:auto}
td.explain{white-space:normal;min-width:190px;max-width:390px;overflow-wrap:anywhere}
@media(max-width:850px){.stats{gap:6px}.stats>div{padding:10px 6px}.stats span{font-size:12px}.stats small{display:none}.tabs button{padding:8px}.group{gap:8px}.column span{font-size:11px}}
@media(max-width:640px){.plot{height:auto;display:grid;margin:0;gap:35px}.group{height:108px;border-bottom:1px solid #365371;gap:20px;margin:24px 0 26px}.tick{display:none}.column span{font-size:13px}.stats{grid-template-columns:100%}.stats span{display:none}.stats strong{float:right;margin:0}.stats b{font-size:13px}.tools{gap:10px}.legend{font-size:12px}}
</style>
