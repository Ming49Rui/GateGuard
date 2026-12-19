<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from './elements'
import GridArt from './GridArt.vue'
import { Play } from 'lucide-vue-next'
import { actions, phases, modeName, terminal, confirmAction, useSession, date, reviewHint } from './store'
import Chart from './Chart.vue'
import Scenarios from './Scenarios.vue'
import PowerDraft from './PowerDraft.vue'
import {tasks,datasetName} from './store'
import Timeline from './Timeline.vue'

const store=useSession(), router=useRouter(), route=useRoute()
const run = computed(()=>route.params.id?store.runs.find(r=>r.id===route.params.id):undefined)
const authorized = computed(()=>store.admin || store.user?.services.includes('collector'))
const checked = ref<number[]>([])
const reloadConfig = ref(false)
const note = ref('')
const reloadRule = 'collector-collector-config'
const choosing = computed(()=>!!run.value?.basis && permitted.value.includes('submit'))
const permitted = computed(()=>{
  const r=run.value
  if(!r || !store.user) return []
  const owner=r.applicant===store.user.username
  return r.allowed_actions.filter(a=>{
    if(a==='submit') return owner && r.phase==='awaiting_submit'
    if(a==='approve'||a==='reject'||a==='publish')
      return store.admin && !owner && r.phase===(a==='publish'?'awaiting_publish':'awaiting_review')
    return true
  })
})
const reviewing = computed(()=>permitted.value.some(a=>['approve','submit'].includes(a)))
const guide=computed(()=>{
  const r=run.value
  if(!r || terminal(r)) return ''
  if(store.syncError) return '同步中断，请等待重新连接。'
  if(r.pending_action) return reviewHint(r)
  if(r.phase==='awaiting_submit') return permitted.value.includes('submit')
    ? '请逐条核对权限，点击「提交审核」并确认。'
    : '等待申请人 '+r.applicant+' 点击「提交审核」。提交后管理员才能审核。'
  if(r.phase==='awaiting_review') return permitted.value.includes('approve')
    ? '请逐条核对权限并点击「审核通过」。收到确认后可直接发布。'
    : reviewHint(r)
  if(r.phase==='awaiting_publish') return permitted.value.includes('publish')
    ? '审核已通过。请点击「发布策略」开始执行，无需再次提交。'
    : '审核已通过，等待管理员发布策略。'
  return ''
})
watch(()=>[run.value?.id,run.value?.candidate_sha256,run.value?.phase].join(':'),()=>{ checked.value=[]; reloadConfig.value=false; note.value="" })
const descriptions: Record<string,string>={
  start:'为 collector 新建独立实验并采集正常访问记录。',
  stop:'本次实验将结束，无法继续执行后续步骤。',
  submit:'确认已逐条核对下列规则，提交后由另一位管理员审核。',
  approve:'确认已核对全部权限。审核通过后还需要单独发布。',
  publish:'确认发布这份经过审核的策略并执行验证。',
  attack_config:'仅在实验区尝试越权写入配置并检查裁决结果。',
  recover:'仅破坏本次隔离实验的采样文件。系统核对异常后将自动选择可信快照并补回已确认的采样。',
}
const levels={low:'低',medium:'中',high:'高'}
const rank={low:0,medium:1,high:2}
const roles:Record<string,string>={collector:'采集',analyzer:'分析',reporter:'报告'}
const discrepancies=ref(false)
watch(()=>run.value?.id,()=>{ discrepancies.value=false })
const findings=computed(()=>{
  const r=run.value
  if(!r) return []
  return (r.local_review||[]).map((item,i)=>{
    const model=r.advice?.items.find(x=>x.id===item.id)
    const priority=model && rank[model.risk]>rank[item.risk]?model.risk:item.risk
    return {item,model,rule:r.rules[i],priority,diff:!!model&&item.risk!==model.risk}
  }).sort((a,b)=>Number(b.diff)-Number(a.diff)||rank[b.priority]-rank[a.priority])
})
const differences=computed(()=>findings.value.filter(x=>x.diff))
async function consult(){
  const r=run.value
  if(!r || !await confirmAction(r.basis?'生成权限建议':'请 DeepSeek 复核','发送服务和文件代号、阶段、读写动作、访问统计及职责标准。可能产生费用，不发送原始电力读数。建议需人工确认。')) return
  if(run.value?.id!==r.id || run.value.candidate_sha256!==r.candidate_sha256) return
  await store.mutate(async()=>{
    await store.api('advisor/review/'+r.id,{candidate_sha256:r.candidate_sha256})
    if(r.basis) checked.value=[]
    await store.refresh()
  })
}
function label(action:string) {
  if (run.value?.mode==='offline'&&['publish','recover','attack_config'].includes(action)) return '模拟'+actions[action]
  return actions[action]||action
}
async function perform(action:string) {
  const before = run.value
  let reason=''
  const selection = choosing.value && action==='submit' ? reloadConfig.value : undefined
  if(selection!==undefined) reason=note.value.trim()
  if (action==='approve' && before?.basis && before.local_review.some(x=>x.risk==='medium')) {
    const result=await ElMessageBox.prompt('请填写中风险权限的授权依据','确认审核通过',{
      inputType:'textarea', inputPattern:/\S/, inputErrorMessage:'请填写理由',confirmButtonText:'审核通过',cancelButtonText:'取消',
    }).catch(()=>null)
    if (!result) return
    reason=result.value.trim()
  } else if (action==='reject') {
    const result=await ElMessageBox.prompt('请说明需调整的权限或文件','驳回策略',{
      inputType:'textarea', inputPattern:/\S/, inputErrorMessage:'请输入驳回原因', confirmButtonText:'确认驳回',cancelButtonText:'取消',
    }).catch(()=>null)
    if (!result) return
    reason=result.value.trim()
  } else if (descriptions[action] && !await confirmAction(label(action),modeName(before?.mode||store.mode)+' · '+descriptions[action]+(selection===undefined?'':selection?' 本次允许采集期间重新读取配置。':' 本次仅在启动时读取配置。'))) return
  if (store.syncError || before?.id!==run.value?.id || before?.candidate_sha256!==run.value?.candidate_sha256 ||
      (before && (before.phase!==run.value?.phase || !permitted.value.includes(action)))) return
  store.mutate(async()=>{
    const updated = await store.execute(before,action,reason,selection)
    router.replace('/experiment/'+encodeURIComponent(updated.id))
  })
}
</script>
<template>
  <section v-if="!run" class="launch">
    <article class="empty" v-if="!store.synced || route.params.id || !authorized">
      {{!store.synced?'等待同步':route.params.id?'未找到实验':'你尚未获得 collector 服务权限，请联系管理员开通。'}}
    </article>
    <template v-else>
      <p v-if="store.mode==='offline'" class="notice">离线模式只验证本地数据，模拟发布后结束，不执行内核拦截与恢复。</p>
      <p v-else>选择实验场景，核对需要的文件权限。由另一名管理员审核并发布后，Linux 开始执行限权。</p>
      <div v-if="store.startBlock" class="notice" role="status">{{store.startBlock}}</div>
      <template v-else>
        <Scenarios v-if="store.mode==='linux'"/>
        <details :open="store.mode==='offline'"><summary style="cursor:pointer">专项实验 · 文件恢复与配置保护</summary>
        <article>
          <GridArt kind="collector" :selected="false"/>
          <small>单采集 · collector</small><h3>采集权限与文件恢复</h3>
          <p>从正常访问中整理文件权限。Linux 环境下可验证越权写入拦截和受损采样恢复。</p>
          <button class="primary" @click="perform('start')" :disabled="store.busy||!!store.syncError"><Play/>启动实验</button>
        </article>
        </details>
      </template>
    </template>
    <RouterLink class="link" to="/history">查看实验记录</RouterLink>
  </section>
  <template v-else>
    <article>
      <div class="row">
        <h3>{{datasetName(run)}} {{run.task?tasks[run.task]:""}} · {{modeName(run.mode)}} <span class="tag">{{phases[run.phase]||run.phase}}</span></h3>
        <RouterLink class="link" to="/experiment" v-if="terminal(run)">新建实验</RouterLink>
        <small v-else>{{store.syncError?'状态未知':run.mode==='offline'?'模拟环境 · 无内核保护':run.protection?'内核保护生效':'未启用限权'}}</small>
      </div>
      <div class="meta"><code>{{run.id}}</code><span>创建于 {{date(run.created_at)}}</span><span>申请人 {{run.applicant}}</span><span>审核人 {{run.reviewer||'—'}}</span><span>发布人 {{run.publisher||'—'}}</span></div>
      <div v-if="guide" class="notice" role="status">{{guide}}</div>
      <p v-if="!guide || (!permitted.length && !run.pending_action && run.phase==='awaiting_publish')">{{run.message}}</p>
      <template v-if="run.recovery">
        <div class="row"><h3>采样文件完整性</h3>
          <span class="tag" :class="{green:run.recovery.state==='restored'}">{{run.recovery.state==='restored'?'恢复验证通过':terminal(run)?'监测结束':run.recovery.state==='watching'?'正在核对':'已发现异常'}}</span>
        </div>
        <p v-if="run.recovery.state==='watching'">本次实验已建立 {{run.recovery.points}} 个只读快照。监测期间若采样文件与已确认记录不符，将自动恢复一次。</p>
        <div v-else class="meta">
          <span>恢复点 · {{run.recovery.point==='periodic'?'近期快照':'基线快照'}}</span>
          <span>校验未通过 {{run.recovery.rejected}} 个</span>
          <span>故障前确认 {{run.recovery.confirmed}} 条</span>
          <template v-if="run.recovery.state==='restored'">
            <span>补回 {{run.recovery.replayed}} 条</span><span>丢失 {{run.recovery.lost}} 条</span>
            <span>恢复用时 {{run.recovery.rto_ms}} ms</span><span>策略绑定第 {{run.recovery.generation}} 代</span>
          </template>
        </div>
      </template>
      <template v-if="run.service==='power'">
        <template v-if="run.dataset==='uci235'">
          <div class="row"><h3>居民用电记录 · 2006-12-17</h3>
            <span class="tag" :class="{amber:run.demand?.high_now}">{{run.demand?.high_now?'持续高负荷':run.demand?'实测数据回放':'等待采集'}}</span></div>
          <div class="meta" v-if="run.demand">
            <span>累计用电 <b>{{run.demand.energy_kwh}} kWh</b></span>
            <span>峰值 <b>{{run.demand.peak_kw}} kW</b> · {{run.demand.peak_at}}</span>
            <span>持续高负荷 {{run.demand.high_periods}} 段 · 最长 {{run.demand.longest_minutes}} 分钟</span>
          </div>
          <p>连续两个 15 分钟时段平均功率达到 3 kW，计为一段高负荷。此演示阈值仅用于业务分析，不参与越权判定。</p>
          <small>法国当地时间 · 模拟 Modbus TCP · Hebrail 与 Berard，<a href="https://doi.org/10.24432/C58K54" target="_blank" rel="noopener noreferrer">UCI 235</a>，CC BY 4.0，分钟数据经聚合。</small>
        </template>
        <div class="row"><h3>{{datasetName(run)}} · {{run.counts?.samples||0}} / {{run.dataset==="kelmarsh"?90:96}} 条</h3>
          <span>已核验 {{run.counts?.events||0}} 条访问 · 拦截 {{run.counts?.blocked||0}} 次</span></div>
        <div class="table"><table>
          <thead><tr><th>服务与进程</th><th>已处理</th><th>审计记录</th><th>禁止读取</th><th>内核拦截</th></tr></thead>
          <tbody><tr v-for="stage in run.stages" :key="stage.name"><td>{{stage.name}} <code v-if="stage.pid">PID {{stage.pid}}</code></td>
            <td><template v-if="stage.processed!=null"><progress :value="stage.processed" :max="stage.total??96" :aria-label="stage.name+'进度'"/> {{stage.processed}} / {{stage.total??96}}</template><template v-else>—</template></td>
            <td>{{stage.events}}</td><td><code>{{stage.probe}}</code></td>
            <td><span class="tag green">{{stage.denied}} 次</span></td></tr></tbody>
        </table></div>
        <div v-if="run.initial_epoch && run.guard_epoch" class="meta">
          <span>共享内核防护 · {{run.stages?.length}} 个独立 cgroup</span>
          <span>策略代次 {{run.initial_epoch}}<template v-if="run.guard_epoch!==run.initial_epoch"> → {{run.guard_epoch}}</template></span>
        </div>
        <small v-if="run.stages?.[0]?.pid">独立 cgroup · 按批次核验访问
          <template v-if="run.stages[0].overlap_ms"> · 服务的内核访问时间段重叠 {{(run.stages[0].overlap_ms/1000).toFixed(2)}} 秒</template>
        </small>
        <small v-else>等待运行记录</small>
      </template>
      <p v-if="run.standard_notice" class="notice">{{run.standard_notice}}</p>
      <template v-if="run.diagnostic?.pid">
        <h3>诊断权限验证 · 进程 {{run.diagnostic.pid}}</h3>
        <p>{{run.diagnostic.device}} · {{run.diagnostic.start}} — {{run.diagnostic.end}}</p>
        <div class="meta">
          <span v-for="(value,name) in {'授权前':run.diagnostic.before,'授权后':run.diagnostic.during,'收权后重新打开':run.diagnostic.after,'沿用已打开文件':run.diagnostic.held}" :key="name">{{name}}
          <b class="tag">{{value==='denied'?'已拒绝':value==='allowed'?'已允许':value||'待测'}}</b></span>
        </div>
      </template>
      <div v-if="run.reason" class="notice">{{run.reason}}</div>
      <div v-if="run.phase==='awaiting_submit' && store.startBlock && run.applicant===store.user?.username" class="notice">{{store.startBlock}}</div>
    </article>
    <article>
      <PowerDraft v-if="run.task && run.options" :run="run" :permitted="permitted" @consult="consult"/>
      <template v-else>
      <div class="row"><h3>{{choosing?"权限初审":"候选权限规则"}} · {{run.rules.length}}</h3><span v-if="reviewing">已核对 {{checked.length}} / {{run.rules.length}}</span></div>
      <template v-if="run.basis">
        <p>行为依据 · {{run.basis.source==='history'?'历史实验 '+run.basis.run_id:'本次隔离试跑'}} · 仅统计正常读写，不含越权测试</p>
        <template v-if="choosing">
          <div class="row">
            <strong>运维初审 · 必要项逐条核对，可选项由你决定</strong>
            <button v-if="!store.admin && !run.advice" class="primary" :disabled="store.busy||!!store.syncError" @click="consult">✦ DeepSeek 生成权限建议</button>
          </div>
          <p v-if="run.advice">已验证 {{run.advice.items.length}} / {{run.rules.length}} 条建议，未通过校验的条目沿用本地检查。建议不会自动勾选。</p>
          <p v-else>当前为本地草稿。未使用模型时，请在下方填写人工核实依据。</p>
        </template>
        <p v-else-if="run.submission_note">运维员说明 · {{run.submission_note}}</p>
      </template>
      <small v-if="run.candidate_sha256">SHA256　<code>{{run.candidate_sha256}}</code></small>
      <div v-if="run.rules.length" class="table"><table>
        <thead><tr><th v-if="reviewing">核对</th><th>资源</th><th>文件路径</th><th>权限</th><th>规则建议</th></tr></thead>
        <tbody><tr v-for="(rule,i) in run.rules" :key="i">
          <td v-if="reviewing"><input type="checkbox" v-model="checked" :value="i" :aria-label="'核对 '+rule.relative_path+' '+rule.action"></td>
          <td><small v-if="rule.subject">{{roles[rule.subject] || rule.subject}} · </small>{{rule.resource_id}}</td><td><code>{{rule.relative_path}}</code></td>
          <td><span class="tag" :class="{amber:/write/i.test(rule.action)}">{{rule.action==='read'?'读取':rule.action==='write'?'写入':rule.action}}</span></td>
          <td class="wrap">{{rule.advice}}
            <label v-if="choosing && rule.rule_id===reloadRule"><br>
              <input type="checkbox" v-model="reloadConfig" @change="checked=checked.filter(x=>x!==i)"> 允许重新读取配置
            </label>
            <template v-if="choosing">
              <div v-if="run.advice?.items.some(a=>a.id===i+1)" style="color:#c7adff">
                ✦ AI · {{levels[run.advice.items.find(a=>a.id===i+1)?.risk || "medium"]}}风险 · {{run.advice.items.find(a=>a.id===i+1)?.suggestion}}
                <br>{{run.advice.items.find(a=>a.id===i+1)?.reason}}
              </div>
              <button v-if="rule.rule_id===reloadRule && run.advice?.items.some(a=>a.id===i+1)" @click="reloadConfig=run.advice?.items.find(a=>a.id===i+1)?.decision==='grant'; checked=checked.filter(x=>x!==i)">采纳此建议</button>
              <small>{{run.local_review[i]?.reason}} · {{run.local_review[i]?.suggestion}}</small>
            </template>
          </td>
        </tr></tbody>
      </table></div>
      <p v-else>暂无候选规则</p>
      <p v-if="choosing">
        最终选择 · {{reloadConfig?'允许采集期间重新读取配置':'仅启动时读取配置'}}。左侧核对框只表示已阅读。
        <textarea v-model="note" rows="3" style="width:100%;margin-top:12px" aria-label="运维员说明" maxlength="500" placeholder="填写业务依据。未使用模型、补充可选权限或缺少必要记录时必填。"></textarea>
      </p>
      <p v-else-if="reviewing">请逐条核对文件和权限，全部勾选后可{{run.allowed_actions.includes('approve')?'审核通过':'提交审核'}}。勾选仅用于本次核对。</p>
      <template v-if="!choosing && run.local_review?.length">
        <div class="row">
          <h3>权限复核</h3>
          <button v-if="!run.basis && permitted.includes('approve')" :disabled="store.busy||!!store.syncError" @click="consult">请 DeepSeek 复核</button>
        </div>
        <p v-if="run.advice">{{run.advice.model}} · {{date(run.advice.ts)}} · {{run.advice.elapsed_ms}} ms · {{run.advice.tokens??'未知'}} tokens · 仅供人工参考</p>
        <p v-else-if="!run.basis">本地按职责核对，尚无模型建议。管理员可在用户管理中配置密钥，人工审批可直接进行。</p>
        <div class="row">
          <span>优先复核 · 高风险 {{findings.filter(x=>x.priority==='high').length}} 项 · 中风险 {{findings.filter(x=>x.priority==='medium').length}} 项</span>
          <button v-if="differences.length" @click="discrepancies=!discrepancies">{{discrepancies?'查看全部':'只看分歧 · '+differences.length}}</button>
          <span v-else-if="run.advice" class="tag green">风险分级一致</span>
        </div>
        <p v-if="differences.length" class="notice">分歧项已置顶，按较高风险提示。请核实职责和实验依据后再决定，建议不会改动规则。</p>
        <div class="table"><table>
          <thead><tr><th>申请与优先级</th><th>本地依据与处理建议</th><th v-if="run.advice">模型风险与建议</th></tr></thead>
          <tbody><tr v-for="{item,model,rule,priority,diff} in discrepancies&&differences.length?differences:findings" :key="item.id">
            <td><span class="tag" :class="{red:priority==='high',amber:priority==='medium'}">{{diff?'有分歧 · ':''}}{{levels[priority]}}风险</span>
              <br>#{{item.id}} {{roles[rule.subject||'collector']}} · {{rule.action==='read'?'读取':'写入'}} <code>{{rule.relative_path}}</code></td>
            <td class="wrap">{{levels[item.risk]}} · {{item.reason}}<br><small>{{item.suggestion}}</small></td>
            <td v-if="model" class="wrap">
              {{levels[model.risk]}} · {{model.reason}}<br><small>{{model.suggestion}}</small>
            </td>
          </tr></tbody>
        </table></div>
      </template>
      </template>
      <div v-if="guide" class="decision-guide">
        <strong>{{store.user?.username}} · {{phases[run.phase]}}</strong>
        <span>{{guide}}</span>
      </div>
      <div v-if="permitted.length" class="controls decisions">
        <button v-for="action in permitted.filter(x=>!run?.task||!['approve','submit'].includes(x))" :key="action" :class="['stop','reject'].includes(action)?'danger':'primary'"
          :disabled="store.busy||!!store.syncError||(action==='submit'&&!!store.startBlock)||(['submit','approve'].includes(action)&&(!run.rules.length||checked.length!==run.rules.length))"
          @click="perform(action)">{{label(action)}}</button>
      </div>
    </article>
    <section class="split"><Chart :run="run" :key="run.id" monitor/><Timeline :run="run"/></section>
  </template>
</template>
