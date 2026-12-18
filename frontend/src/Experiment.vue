<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from './elements'
import GridArt from './GridArt.vue'
import { Play } from 'lucide-vue-next'
import { actions, phases, modeName, terminal, confirmAction, useSession, date, reviewHint } from './store'
import Chart from './Chart.vue'
import Timeline from './Timeline.vue'

const store=useSession(), router=useRouter(), route=useRoute()
const run = computed(()=>route.params.id?store.runs.find(r=>r.id===route.params.id):store.active)
const authorized = computed(()=>store.admin || store.user?.services.includes('collector'))
const checked = ref<number[]>([])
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
watch(()=>[run.value?.id,run.value?.candidate_sha256,run.value?.phase].join(':'),()=>{ checked.value=[] })
const descriptions: Record<string,string>={
  start:'为 collector 新建独立实验并采集正常访问记录。',
  public:'回放法国居民一天的公开用电记录。审核发布后，三个进程将计算用电量、识别高负荷并验证文件权限。',
  power:'按固定权限申请三服务实验。人工发布后并发运行三个服务，约 15 秒，验证期间无法暂停。',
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
  if(!r || !await confirmAction('请 DeepSeek 复核','发送角色、资源类别、读写动作、证据分档及职责上限。可能产生费用，结果仅供参考，不会自动审批。')) return
  if(run.value?.id!==r.id || run.value.candidate_sha256!==r.candidate_sha256) return
  await store.mutate(async()=>{
    await store.api('advisor/review/'+r.id,{candidate_sha256:r.candidate_sha256})
    await store.refresh()
  })
}
function label(action:string) {
  if (run.value?.mode==='offline'&&['publish','recover','attack_config'].includes(action)) return '模拟'+actions[action]
  if(action==='public') return '启动实测数据回放'
  return action==='power'?'三服务限权实验':actions[action]||action
}
async function perform(action:string) {
  const before = run.value
  let reason=''
  if (action==='reject') {
    const result=await ElMessageBox.prompt('请说明需调整的权限或文件','驳回策略',{
      inputType:'textarea', inputPattern:/\S/, inputErrorMessage:'请输入驳回原因', confirmButtonText:'确认驳回',cancelButtonText:'取消',
    }).catch(()=>null)
    if (!result) return
    reason=result.value.trim()
  } else if (descriptions[action] && !await confirmAction(label(action),modeName(before?.mode||store.mode)+' · '+descriptions[action])) return
  if (store.syncError || before?.id!==run.value?.id || before?.candidate_sha256!==run.value?.candidate_sha256 ||
      (before && (before.phase!==run.value?.phase || !permitted.value.includes(action)))) return
  store.mutate(async()=>{
    const updated = await store.execute(before,action,reason)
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
      <div v-else class="scenarios">
        <article v-if="store.mode==='linux'">
          <GridArt kind="meter" :selected="true"/>
          <small>公开数据 · 96 个时段</small><h3>居民用电日报</h3>
          <p>回放一户居民全天的电表读数，检查报告程序能否正常生成日报，同时无法读取原始采样。</p>
          <button class="primary" @click="perform('public')" :disabled="store.busy||!!store.syncError"><Play/>启动实测数据回放</button>
        </article>
        <article v-if="store.mode==='linux'">
          <GridArt kind="analyzer" :selected="false"/>
          <small>双电表 · 合成数据</small><h3>三服务限权</h3>
          <p>通过 Modbus TCP 回放合成读数，分别验证采集、分析和报告服务的读写边界。</p>
          <button class="primary" @click="perform('power')" :disabled="store.busy||!!store.syncError"><Play/>三服务限权实验</button>
        </article>
        <article>
          <GridArt kind="collector" :selected="false"/>
          <small>单采集 · collector</small><h3>采集权限与文件恢复</h3>
          <p>从正常访问中整理文件权限。Linux 环境下可验证越权写入拦截和受损采样恢复。</p>
          <button class="primary" @click="perform('start')" :disabled="store.busy||!!store.syncError"><Play/>启动实验</button>
        </article>
      </div>
    </template>
    <RouterLink class="link" to="/history">查看实验记录</RouterLink>
  </section>
  <template v-else>
    <article>
      <div class="row">
        <h3>{{run.service}} · {{modeName(run.mode)}} <span class="tag">{{phases[run.phase]||run.phase}}</span></h3>
        <RouterLink class="link" to="/experiment" v-if="terminal(run)">{{store.active?'进入当前实验':'新建实验'}}</RouterLink>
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
          <div class="row"><h3>居民用电日报 · 2006-12-17</h3>
            <span class="tag" :class="{amber:run.demand?.high_now}">{{run.demand?.high_now?'持续高负荷':run.demand?'实测数据回放':'等待采集'}}</span></div>
          <div class="meta" v-if="run.demand">
            <span>累计用电 <b>{{run.demand.energy_kwh}} kWh</b></span>
            <span>峰值 <b>{{run.demand.peak_kw}} kW</b> · {{run.demand.peak_at}}</span>
            <span>持续高负荷 {{run.demand.high_periods}} 段 · 最长 {{run.demand.longest_minutes}} 分钟</span>
          </div>
          <p>连续两个 15 分钟时段平均功率达到 3 kW，计为一段高负荷。此演示阈值仅用于业务分析，不参与越权判定。</p>
          <small>法国当地时间 · 模拟 Modbus TCP · Hebrail 与 Berard，<a href="https://doi.org/10.24432/C58K54" target="_blank" rel="noopener noreferrer">UCI 235</a>，CC BY 4.0，分钟数据经聚合。</small>
        </template>
        <div class="row"><h3>{{run.dataset==='uci235'?'单表实测回放':'双表合成回放'}} · {{run.counts?.samples||0}} / 96 条</h3>
          <span>已核验 {{run.counts?.events||0}} 条访问 · 拦截 {{run.counts?.blocked||0}} 次</span></div>
        <div class="table"><table>
          <thead><tr><th>服务与进程</th><th>已处理</th><th>审计记录</th><th>禁止读取</th><th>内核拦截</th></tr></thead>
          <tbody><tr v-for="stage in run.stages" :key="stage.name"><td>{{stage.name}} <code v-if="stage.pid">PID {{stage.pid}}</code></td>
            <td><template v-if="stage.processed!=null"><progress :value="stage.processed" max="96" :aria-label="stage.name+'进度'"/> {{stage.processed}} / 96</template><template v-else>—</template></td>
            <td>{{stage.events}}</td><td><code>{{stage.probe}}</code></td>
            <td><span class="tag green">{{stage.denied}} 次</span></td></tr></tbody>
        </table></div>
        <div v-if="run.initial_epoch && run.guard_epoch" class="meta">
          <span>共享内核防护 · 3 个独立 cgroup</span>
          <span>策略代次 {{run.initial_epoch}}<template v-if="run.guard_epoch!==run.initial_epoch"> → {{run.guard_epoch}} · 已收回采集服务的采样与日志写权限</template></span>
        </div>
        <small v-if="run.stages?.[0]?.pid">独立 cgroup · 每 8 条核验一次
          <template v-if="run.stages[0].overlap_ms"> · 三个服务的内核访问时间段重叠 {{(run.stages[0].overlap_ms/1000).toFixed(2)}} 秒</template>
        </small>
        <small v-else>固定实验权限</small>
      </template>
      <div v-if="run.reason" class="notice">{{run.reason}}</div>
      <div v-if="run.phase==='awaiting_submit' && store.startBlock && run.applicant===store.user?.username" class="notice">{{store.startBlock}}</div>
    </article>
    <article>
      <div class="row"><h3>候选权限规则 · {{run.rules.length}}</h3><span v-if="reviewing">已核对 {{checked.length}} / {{run.rules.length}}</span></div>
      <small v-if="run.candidate_sha256">SHA256　<code>{{run.candidate_sha256}}</code></small>
      <div v-if="run.rules.length" class="table"><table>
        <thead><tr><th v-if="reviewing">核对</th><th>资源</th><th>文件路径</th><th>权限</th><th>规则建议</th></tr></thead>
        <tbody><tr v-for="(rule,i) in run.rules" :key="i">
          <td v-if="reviewing"><input type="checkbox" v-model="checked" :value="i" :aria-label="'核对 '+rule.relative_path+' '+rule.action"></td>
          <td><small v-if="rule.subject">{{roles[rule.subject] || rule.subject}} · </small>{{rule.resource_id}}</td><td><code>{{rule.relative_path}}</code></td>
          <td><span class="tag" :class="{amber:/write/i.test(rule.action)}">{{rule.action==='read'?'读取':rule.action==='write'?'写入':rule.action}}</span></td>
          <td class="wrap">{{rule.advice}}</td>
        </tr></tbody>
      </table></div>
      <p v-else>暂无候选规则</p>
      <p v-if="reviewing">请逐条核对文件和权限，全部勾选后可{{run.allowed_actions.includes('approve')?'审核通过':'提交审核'}}。勾选仅用于本次核对。</p>
      <template v-if="run.local_review?.length">
        <div class="row">
          <h3>权限复核</h3>
          <button v-if="permitted.includes('approve')" :disabled="store.busy||!!store.syncError" @click="consult">请 DeepSeek 复核</button>
        </div>
        <p v-if="run.advice">{{run.advice.model}} · {{date(run.advice.ts)}} · {{run.advice.elapsed_ms}} ms · {{run.advice.tokens??'未知'}} tokens · 仅供人工参考</p>
        <p v-else>本地按职责核对，尚无模型建议。管理员可在用户管理中配置密钥，人工审批可直接进行。</p>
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
      <div v-if="guide" class="decision-guide">
        <strong>{{store.user?.username}} · {{phases[run.phase]}}</strong>
        <span>{{guide}}</span>
      </div>
      <div v-if="permitted.length" class="controls decisions">
        <button v-for="action in permitted" :key="action" :class="['stop','reject'].includes(action)?'danger':'primary'"
          :disabled="store.busy||!!store.syncError||(action==='submit'&&!!store.startBlock)||(['submit','approve'].includes(action)&&(!run.rules.length||checked.length!==run.rules.length))"
          @click="perform(action)">{{label(action)}}</button>
      </div>
    </article>
    <section class="split"><Chart :run="run" :key="run.id" monitor/><Timeline :run="run"/></section>
  </template>
</template>
