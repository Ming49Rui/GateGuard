import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ElMessage, ElMessageBox } from './elements'

export interface User {
  id: number
  username: string
  role: 'rooter' | 'superooter'
  status: 'active' | 'pending' | 'disabled'
  services: string[]
}
type Mode = 'linux' | 'offline'
interface Session { user: User | null; csrf: string; mode?: Mode }
export interface Audit { id: number; ts: string; username: string; action: string; detail: string }
export type Finding={id:number;risk:'low'|'medium'|'high';reason:string;suggestion:string}
export interface Run {
  local_review: Finding[]
  advice?: {items:Finding[];sha256:string;ts:string;model:string;elapsed_ms:number;tokens:number|null}
  id: string
  created_at: string
  updated_at: string
  applicant: string
  service: string
  stages?: {name:string;events:number;denied:number;probe:string;pid?:number;processed?:number;overlap_ms?:number}[]
  counts?: {samples:number;events:number;blocked:number}
  reviewer?: string
  eligible_reviewers?: string[]
  pending_action?: string | null
  publisher?: string
  reason?: string
  phase: string
  mode: Mode
  candidate_sha256: string
  rules: {subject?:string; resource_id:string; relative_path:string; action:string; advice:string}[]
  allowed_actions: string[]
  events: Pick<Audit,'ts'|'action'|'detail'>[]
  message: string
  dataset?: string
  initial_epoch?: number
  guard_epoch?: number
  demand?: {energy_kwh:number;peak_kw:number;peak_at:string;high_periods:number;longest_minutes:number;high_now:boolean}
  telemetry: {ts:string; voltage_v:number; current_a:number; active_power_kw?:number}[]
  protection: boolean
  guard_failure?: boolean
  recovery?: {state:string;points:number;point?:string;confirmed?:number;replayed?:number;lost?:number;rto_ms?:number;generation?:number;rejected?:number}
}
export function reviewHint(run:Run) {
  if (run.pending_action) return (actions[run.pending_action] || '操作')+'已请求，等待 Linux 确认。'
  if (run.phase!=='awaiting_review') return ''
  if (!run.eligible_reviewers) return '等待超级管理员审核，正在核对审核人。'
  if (!run.eligible_reviewers.length) return '暂无可审核账号。申请人不能自审。可启用另一名超级管理员，或结束本次实验后改用运维员账号重新发起。'
  return '等待超级管理员审核 · 可审核账号　'+run.eligible_reviewers.join('、')
}
export const phases: Record<string,string> = {
  starting:'启动中', collecting:'采集中', awaiting_submit:'待提交', awaiting_review:'待审核',
  awaiting_publish:'待发布', publishing:'发布中', awaiting_recovery:'完整性监测', monitoring:'恢复后采样',
  completed:'已完成', stopped:'已停止', rejected:'已驳回', failed:'失败', interrupted:'已中断',
  testing:'验证中', recovering:'恢复中',
}
export const actions: Record<string,string> = {
  submit:'提交审核', approve:'审核通过', reject:'驳回', publish:'发布策略', stop:'结束实验',
  sample:'立即采样', attack_config:'测试越权写入', recover:'注入采样故障', start:'启动实验',
  login:'登录', logout:'退出登录', register:'注册申请', drill:'隔离故障演示',
}
export const roleName = (role: string) => role === 'superooter' ? '超级管理员' : '运维员'
export const modeName = (mode: Mode) => mode === 'offline' ? '离线模拟' : 'Linux 实验'
export const terminal = (run: Run) => ['stopped','completed','rejected','failed','interrupted'].includes(run.phase)
export function date(ts?: string, short=false) {
  if (!ts) return '—'
  const d = new Date(ts)
  if (Number.isNaN(+d)) return ts
  return short ? d.toLocaleTimeString('zh-CN',{hour12:false}) : d.toLocaleString('zh-CN',{hour12:false})
}
export const namePattern = '[a-zA-Z0-9一-龥][a-zA-Z0-9一-龥._\\-]{1,31}'
export const nameHint = '2–32 位，可用中英文、数字、点、下划线和短横线，首位须为文字或数字'
export async function confirmAction(title: string, message: string) {
  return ElMessageBox.confirm(message, title, { confirmButtonText:title, cancelButtonText:'取消',
    type:'warning', closeOnClickModal:false }).then(()=>true,()=>false)
}

export const useSession = defineStore('session', () => {
  const user = ref<User|null>(null)
  const mode = ref<Mode>('offline')
  const runs = ref<Run[]>([])
  const admin = computed(()=>user.value?.role === 'superooter')
  const active = computed(()=>runs.value.find(r=>!terminal(r)))
  const pending = computed(()=>runs.value.filter(r=>r.phase==='awaiting_review'||r.phase==='awaiting_publish'))
  const syncError = ref('')
  const startBlock = ref('')
  const switched = ref(false)
  const synced = ref('')
  const busy = ref(false)
  let csrf = ''
  let generation = 0
  let request = 0
  function session(s?: Session) {
    if (user.value?.id !== s?.user?.id) {
      generation++
      runs.value = []
      syncError.value = synced.value = startBlock.value = ''
    }
    user.value = s?.user ?? null
    csrf = s?.csrf ?? ''
    if (s?.mode) mode.value = s.mode
  }
  async function api<T>(url: string, data?: object, silent=false): Promise<T> {
    const before = generation
    try {
      const response = await fetch('/api/'+url,{
        method: data ? 'POST':'GET', cache:'no-store', signal:AbortSignal.timeout(30000),
        headers: data ? {'Content-Type':'application/json','X-CSRF-Token':csrf} : csrf ? {'X-CSRF-Token':csrf} : {},
        body: data ? JSON.stringify(data) : undefined,
      })
      const result = await response.json().catch(()=>null)
      if (before!==generation) throw new Error('会话已更换')
      if (response.status===403 && result?.session_changed && user.value) {
        session()
        switched.value = true
        throw new Error('会话已切换')
      }
      if (response.status===401 && user.value) {
        session()
        ElMessage.warning('登录已失效，请重新登录')
      }
      if (!response.ok || !result) throw new Error(result?.error || '服务返回异常，请刷新后核对结果')
      return result
    } catch (err) {
      const message = err instanceof TypeError || err instanceof DOMException ? '连接失败，请检查服务并刷新确认操作结果' : (err as Error).message
      if (!silent && before===generation) ElMessage.error(message)
      throw new Error(message)
    }
  }
  async function refresh() {
    if (!user.value) return
    const ticket = ++request, before = generation
    try {
      const result = await api<{runs: Run[]; mode:Mode; viewer_id:number; start_block?:string}>('runs',undefined,true)
      if (ticket!==request || before!==generation) return
      if (result.viewer_id!=null && result.viewer_id!==user.value?.id) {
        session()
        switched.value=true
        return
      }
      mode.value = result.mode
      startBlock.value = result.start_block || ''
      runs.value = result.runs
      synced.value = date(new Date().toISOString(),true)
      syncError.value = ''
    } catch (e) {
      if (before===generation && ticket===request) syncError.value = (e as Error).message
    }
  }
  async function mutate(task:()=>Promise<void>) {
    if (busy.value) return
    busy.value = true
    try { await task() } catch { /* api reports failures */ }
    finally { busy.value = false }
  }
  async function execute(run?:Run, action='start', reason='') {
    const path = run ? 'runs/'+encodeURIComponent(run.id)+'/'+action : 'runs'
    const data = run ? {candidate_sha256:run.candidate_sha256, ...(reason ? {reason}:{})}
      : action==='public'?{service:'power',dataset:'uci235'} : action==='power'?{service:'power'}:{}
    const {run: updated} = await api<{run: Run}>(path, data)
    request++
    runs.value = [updated,...runs.value.filter(r=>r.id!==updated.id)]
    await refresh()
    return updated
  }
  return { user, mode, runs, admin, active, pending, syncError, startBlock, switched, synced, busy, api, refresh, mutate, execute, session,
    async restore() { session(await api<Session>('session')) },
    async login(data: object) { session(await api<Session>('login',data)) },
  }
})
