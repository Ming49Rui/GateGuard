"use strict";
const boot=JSON.parse(document.getElementById("run-data").textContent);
const $=id=>document.getElementById(id);
const text=(id,value)=>{if($(id))$(id).textContent=value??"未知";};
const node=(tag,value,cls)=>{const el=document.createElement(tag);if(value!=null)el.textContent=value;if(cls)el.className=cls;return el;};
const date=value=>{if(!value)return "—";const d=new Date(value);return Number.isNaN(d.getTime())?value:d.toLocaleString("zh-CN",{hour12:false});};
const time=value=>{if(!value)return "—";const d=new Date(value);return Number.isNaN(d.getTime())?value:d.toLocaleTimeString("zh-CN",{hour12:false});};
const verdicts={allow:"允许",deny:"拒绝",would_deny:"预计拒绝",unsupported:"未支持"};
const results={success:"成功",failed:"失败",unknown:"未知"};
const phases={collecting:"采集正常记录",awaiting_review:"等待审核",awaiting_publish:"等待发布",testing:"限权验证中",awaiting_recovery:"等待恢复演示",recovering:"正在恢复",monitoring:"恢复后采样",completed:"已完成",stopped:"已停止",failed:"实验失败"};
const modes={enforcing:"限权",permissive:"仅记录",learning:"学习观察",unknown:"未知"};
let currentData=boot,currentWorkflow=boot.workflow,eventPage=0,lastTimeline="",candidateKey="";
const pending=new Map();
function protection(data){
 const r=data.runtime;
 if(data.historical||!r)return {label:"已保存记录 · 非当前保护状态",tone:"neutral"};
 if(r.state==="running"&&r.active===true)return {label:"内核保护正在生效",tone:"good"};
 if(r.state==="running"&&r.active===false)return {label:"观察中 · 尚未启用限权",tone:"warning"};
 if(r.active===false&&["completed","stopped"].includes(r.state))return {label:"实验已结束 · 保护已卸载",tone:"neutral"};
 return {label:"当前保护状态无法确认",tone:"warning"};
}
function workflow(data){
 const flow=data.workflow||{},r=data.runtime,current=flow.phase;
 currentWorkflow=flow;
 const hints={collecting:["等待正常访问采集完成","系统正在整理记录和生成候选规则，无需手动操作。"],awaiting_review:["请核对候选规则并填写审核人","点击“审核通过”后，仍需单独点击“发布策略并验证”。"],awaiting_publish:["请发布已审核的规则","点击“发布策略并验证”，取得真实内核安装回执后生效。"],testing:["等待真实读写验证完成","正在执行正常访问与越权尝试，请留意任务记录。"],awaiting_recovery:["可以开始恢复演示了","正常验证已完成，点击“损坏数据并恢复”；不用等访问数达到某个值。"],recovering:["正在恢复，请稍候","系统将停止旧进程、恢复文件、重建保护并核对新采样。"],monitoring:["观察恢复后的采样与保护","可尝试越权修改配置、立即采样，或结束本次实验保存证据。"],completed:["本次实验已结束","可以在历史实验报告中查看已保存的记录。"],stopped:["本次实验已停止","请核对证据下载与校验状态；网页不会自动开始下一轮。"],failed:["请检查实验错误","保留已有记录，不将未完成的步骤显示为通过。"]};
 let hint=hints[current]||[data.historical?"查看这次实验的各项结果":"查看已保存的实验记录","从左侧切换权限、访问、恢复与证据页面。"];
 if(r?.state==="disconnected")hint=["实验连接中断","无法确认当前保护状态，请检查终端与虚拟机连接。"];
 if(data.historical)hint=["当前为历史报告，只读查看","可在左侧切换这次实验的访问记录、恢复结果和原始证据。"];
 text("next-step",hint[0]);text("next-detail",hint[1]);text("phase-badge",phases[current]||"已保存结果");text("workflow-phase",phases[current]||"等待会话");
 const list=$("workflow-steps");
 if(list){
  list.replaceChildren();
  const keys=["collecting","awaiting_review","awaiting_publish","testing","recovering","monitoring"],names=["采集记录","人工审核","发布规则","限权验证","恢复文件","重新采样"];
  let index=keys.indexOf(current);if(current==="awaiting_recovery")index=3;
  keys.forEach((key,i)=>{let state=index===i?"active":index>i?"done":"";
   if(["completed","stopped"].includes(current))state="";
   if(["completed","stopped"].includes(current)&&flow.review&&i<=1)state="done";
   if(["completed","stopped"].includes(current)&&data.profile?.status==="approved"&&i===2)state="done";
   if(data.recovery?.outcome==="restored")state="done";
   const el=node("div",null,"flow-step "+state);el.append(node("span",state==="done"?"✓":String(i+1)),node("b",names[i]));list.append(el);
  });
 }
 for(const receipt of flow.receipts||[])pending.delete(receipt.request_id);
 const waiting=new Set(pending.values());
 document.querySelectorAll("button[data-action]").forEach(button=>{button.disabled=!boot.control_enabled||!["running"].includes(r?.state)||!(flow.allowed_actions||[]).includes(button.dataset.action)||waiting.has(button.dataset.action);});
 const candidate=flow.candidate;
 if(candidate&&$("candidate-summary")&&candidateKey!==candidate.sha256){
  candidateKey=candidate.sha256;const box=$("candidate-summary");box.replaceChildren();
  for(const rule of candidate.rules||[]){const el=node("div",null,"candidate-rule");el.append(node("code",`${rule.resource.resource_id}/${rule.resource.relative_path}`),node("span",rule.actions.map(a=>a==="read"?"读取":a==="write"?"写入":a).join(" · "),"badge blue"),node("small",`${rule.support_count??"未知"} 条正常访问来源`));box.append(el);}
  const coverage=candidate.validation?.coverage;box.append(node("p",`正常验证覆盖：${Number.isFinite(coverage)?(coverage*100).toFixed(0)+"%":"未知"} · 独立测试未参与规则生成`,"candidate-validation"));
  text("candidate-hash",`候选摘要 ${candidate.sha256}`);text("candidate-proof",JSON.stringify(candidate,null,2));
 }
 const last=flow.receipts?.at(-1);if(last&&!pending.size){text("action-feedback",`${({approve:"审核",publish:"发布",recover:"恢复",sample:"采样",stop:"停止",reject:"拒绝",attack_config:"越权测试"}[last.action])||last.action}：${last.message}`);$("action-feedback")?.classList.toggle("error",last.status==="failed"||last.status==="rejected");}
}
function chart(values){
 const svg=$("sample-chart");if(!svg)return;
 const points=(values||[]).filter(p=>Number.isFinite(p.voltage_v)).slice(-60),ns="http://www.w3.org/2000/svg";
 svg.replaceChildren();const part=(tag,attrs,value)=>{const el=document.createElementNS(ns,tag);for(const [key,val]of Object.entries(attrs))el.setAttribute(key,val);if(value!=null)el.textContent=value;return el;};
 if(!points.length){svg.append(part("text",{x:30,y:115},"暂无采样；审核发布后等待采集进程产生记录"));text("sample-count","暂无样本");return;}
 const min=Math.min(...points.map(p=>p.voltage_v))-.2,max=Math.max(...points.map(p=>p.voltage_v))+.2;
 for(let i=0;i<4;i++){const y=25+i*52;svg.append(part("line",{x1:60,x2:700,y1:y,y2:y,stroke:"#243b55","stroke-dasharray":"3 5"}),part("text",{x:5,y:y+4},(max-(max-min)*i/3).toFixed(1)));}
 const coords=points.map((p,i)=>[60+i*640/Math.max(1,points.length-1),181-(p.voltage_v-min)/(max-min)*156]);
 const defs=part("defs",{}),gradient=part("linearGradient",{id:"chart-fill",x1:0,y1:0,x2:0,y2:1});gradient.append(part("stop",{offset:"0%","stop-color":"#4ba5ed","stop-opacity":.3}),part("stop",{offset:"100%","stop-color":"#4ba5ed","stop-opacity":0}));defs.append(gradient);svg.append(defs);
 svg.append(part("path",{d:`M 60 195 L ${coords.map(p=>p.join(" ")).join(" L ")} L ${coords.at(-1)[0]} 195 Z`,fill:"url(#chart-fill)"}),part("polyline",{points:coords.map(p=>p.join(",")).join(" "),fill:"none",stroke:"#58b8ef","stroke-width":2.5,"stroke-linejoin":"round"}),part("circle",{cx:coords.at(-1)[0],cy:coords.at(-1)[1],r:4,fill:"#78e8dd"}),part("text",{x:60,y:224},time(points[0].source_time)),part("text",{x:700,y:224,"text-anchor":"end"},time(points.at(-1).source_time)));
 text("sample-count",`${points.length} 条近期记录 · 最近 ${points.at(-1).voltage_v.toFixed(2)} V`);
}
function timeline(data){
 const list=$("live-timeline");if(!list)return;
 const all=data.runtime?.timeline||[],unique=[];
 for(const entry of all){if(unique.at(-1)?.message===entry.message)unique[unique.length-1]=entry;else unique.push(entry);}
 const entries=unique.slice(-40),signature=JSON.stringify(entries);if(signature===lastTimeline)return;lastTimeline=signature;
 const follow=list.scrollHeight-list.scrollTop-list.clientHeight<50;list.replaceChildren();
 for(const entry of entries){const el=node("li");el.append(node("time",time(entry.ts)),node("span",entry.message));list.append(el);}
 if(!entries.length)list.append(node("li",data.historical?"此报告没有保留任务动态，可查看访问与恢复证据。":"等待真实任务记录"));
 if(follow)list.scrollTop=list.scrollHeight;
}
function events(data){
 const body=$("event-rows");if(!body)return;
 const resource=$("resource-filter")?.value||"",verdict=$("verdict-filter")?.value||"",search=($("event-search")?.value||"").trim().toLocaleLowerCase();
 const outcomes=new Map((data.outcomes||[]).map(o=>[o.operation_id,o])),decisions=new Map((data.decisions||[]).map(d=>[d.event_id,d]));
 const rows=[...(data.events||[])].reverse().filter(e=>(!resource||e.resource_id===resource)&&(!verdict||decisions.get(e.event_id)?.verdict===verdict)&&(!search||(e.path||"").toLocaleLowerCase().includes(search)));
 const pages=Math.max(1,Math.ceil(rows.length/100));eventPage=Math.min(eventPage,pages-1);body.replaceChildren();
 for(const event of rows.slice(eventPage*100,eventPage*100+100)){
  const tr=node("tr"),when=node("td"),clock=node("time",date(event.ts));clock.title=event.ts;when.append(clock);const file=node("td"),code=node("code",event.path||"路径未知");file.append(code);
  const actual=outcomes.get(event.operation_id)||event,d=decisions.get(event.event_id);const decision=node("td");decision.append(node("span",d?(verdicts[d.verdict]||d.verdict):"未提供",`badge ${d?.enforced&&d.verdict==="deny"?"red":"blue"}`));
  tr.append(when,file,node("td",({read:"读取",write:"写入"}[event.operation])||event.operation),node("td",`${results[actual.result]||actual.result||"未知"}${actual.errno?` (errno=${actual.errno})`:""}`),decision,node("td",d?.enforced?"是":"否 / 未确认"));body.append(tr);
 }
 if(!rows.length){const td=node("td","没有符合条件的访问记录","empty");td.colSpan=6;const tr=node("tr");tr.append(td);body.append(tr);}
 text("events-page",`第 ${eventPage+1} / ${pages} 页 · ${rows.length} 条${data.live_enabled?"近期记录，完整记录结束后保存":"已保存记录"}`);$("events-prev").disabled=eventPage===0;$("events-next").disabled=eventPage>=pages-1;
}
function recent(data){
 const box=$("recent-events");if(!box)return;box.replaceChildren();const ds=new Map((data.decisions||[]).map(d=>[d.event_id,d]));
 for(const event of [...(data.events||[])].slice(-5).reverse()){const el=node("div",null,"recent-row"),d=ds.get(event.event_id),path=node("code",(event.path||"未知路径").split("/").slice(-3).join("/"));path.title=event.path||"";el.append(node("time",time(event.ts)),path,node("span",({read:"读取",write:"写入"}[event.operation])||event.operation),node("span",d?verdicts[d.verdict]||d.verdict:"未提供",`badge ${d?.enforced&&d.verdict==="deny"?"red":"blue"}`));box.append(el);}
 if(!box.children.length)box.append(node("div","访问记录产生后显示在这里","empty"));
}
function rules(data){
 document.querySelectorAll("[data-rules]").forEach(box=>{box.replaceChildren();const rows=(data.rules||[]).filter(r=>r.resource.resource_id===box.dataset.rules);for(const rule of rows){box.append(node("code",rule.resource.relative_path));for(const action of rule.actions)box.append(node("span",action==="read"?"读取":action==="write"?"写入":action,"badge blue"));}if(!rows.length)box.append(node("span","无已安装的允许规则"));});
 const body=$("rules-table");if(!body)return;body.replaceChildren();for(const rule of data.rules||[]){const tr=node("tr");tr.append(node("td",rule.resource.resource_id),node("td",rule.resource.relative_path),node("td",rule.actions.map(a=>a==="read"?"读取":a==="write"?"写入":a).join(" / ")),node("td",rule.support_count==null?"见原始依据":`${rule.support_count} 条访问来源`),node("td",({approved:"已审核",pending:"待审核"}[rule.review_status])||rule.review_status||"未提供"));body.append(tr);}if(!body.children.length){const td=node("td","暂无已加载规则；候选规则可在实时演示页面查看","empty");td.colSpan=5;const tr=node("tr");tr.append(td);body.append(tr);}
}
function recovery(data){
 const report=data.recovery,incident=data.incident;
 text("recovery-state",report?({restored:"已恢复",failed:"恢复失败",incomplete:"未完成"}[report.outcome]||report.outcome):"尚未执行");
 const steps=$("recovery-steps");if(steps){steps.replaceChildren();const states=new Set((incident?.history||[]).map(s=>s.to));for(const [name,state]of [["隔离留证","evidence_saved"],["确认退出","stopped"],["恢复文件","verifying"],["重建保护","verifying"],["重新采样","restored"]]){const done=states.has(state)||report?.outcome==="restored",el=node("div");el.append(node("span",done?"✓":String(steps.children.length+1),done?"step-done":""),node("b",name),node("small",done?"已核验":"等待执行"));steps.append(el);}}
 const metrics=$("recovery-metrics");if(metrics){metrics.replaceChildren();for(const [label,key,unit]of [["恢复耗时","rto_ms","ms"],["恢复点差距","rpo_ms","ms"],["正常记录损失","lost_legitimate_records","条"]]){const el=node("div",label);el.append(node("strong",report?.[key]==null?"未知":`${report[key]} ${unit}`));metrics.append(el);}}
 text("recovery-note","恢复耗时可能包含演示停顿，不作为性能结论。未测量的数据损失保持未知，不显示为零。");
 const summary=$("recovery-summary");if(summary){summary.replaceChildren();for(const [name,value]of [["事故编号",report?.incident_id||incident?.incident_id],["恢复结果",report?.outcome],["快照编号",report?.point_id||report?.snapshot_id],["核验说明",report?"完整恢复依据见下方原始证据":"暂无恢复报告"]])summary.append(node("dt",name),node("dd",value||"未提供"));}
 text("recovery-proof",report?JSON.stringify(report,null,2):"暂无恢复报告");
}
function render(data){
 currentData=data;const r=data.runtime,summary=data.experiment_summary,states={connecting:"连接虚拟机中",running:"实时连接正常",completed:"实验已结束",failed:"实验失败",disconnected:"连接中断",stopped:"实验已停止"};
 text("connection-state",data.historical?"历史报告 · 只读":r?(states[r.state]||r.state):"已保存记录");const p=protection(data);text("protection-state",p.label);if($("protection-state"))$("protection-state").className="status-pill "+p.tone;
 text("live-message",r?.message||"当前展示已保存的实验结果");text("live-samples",r?.sample_count??summary?.sample_count??(data.telemetry||[]).length);text("live-operations",r?.operation_count??summary?.operation_count??"—");text("live-updated",date(r?.received_at||r?.updated_at));
 text("event-count",r?.event_count??data.metadata?.collection_summary?.event_count??(data.events||[]).length);text("blocked-count",r?.blocked_count??(data.decisions||[]).filter(d=>d.enforced&&d.verdict==="deny").length);
 text("session-label",data.workflow?.session_id||data.metadata?.run_id||summary?.session_id||"尚未登记");text("service-name",data.target?.service_id||"未登记");text("instance-name",data.target?.instance_id||"暂无实例");
 const mode=modes[data.metadata?.mode]||data.metadata?.mode||"未知";text("run-mode",data.historical||!r?"实验时："+mode:mode);text("profile-status",({approved:"已批准",candidate:"候选规则"}[data.profile?.status])||data.profile?.status||"未加载");text("rule-count",`${(data.rules||[]).length} 条规则`);
 text("reviewer-display",data.workflow?.review?.reviewer||summary?.reviewer||"未审核");text("gateway-health",({healthy:r?.state==="running"?"正常采集":"结束前采集正常",unhealthy:"异常",degraded:"待检查"}[data.gateway_health?.status])||"尚未检查");
 const checks=data.checksums||{},label=({ok:"已通过",collecting:"采集中",pending_download:"待下载",failed:"校验失败",missing:"缺少清单"}[checks.status])||"待核验";text("checksum-state",label);text("checksum-count",`${checks.checked||0} 项文件核验`);text("checksum-number",checks.checked??"—");text("evidence-status",label);$("checksum-state")?.classList.toggle("green",checks.status==="ok");
 const errors=$("checksum-errors");if(errors){errors.replaceChildren();if(checks.failed?.length)errors.append(node("p",checks.failed.join("；"),"notice warning"));}
 for(const [id,value]of [["target-proof",data.target],["rules-proof",data.rules],["workflow-proof",data.workflow],["initial-proof",data.initial],["final-proof",data.final]])text(id,JSON.stringify(value||{},null,2));
 workflow(data);chart(data.telemetry);timeline(data);events(data);recent(data);rules(data);recovery(data);
}
for(const id of ["resource-filter","verdict-filter","event-search"])$(id)?.addEventListener(id==="event-search"?"input":"change",()=>{eventPage=0;events(currentData);});
$("events-prev")?.addEventListener("click",()=>{eventPage=Math.max(0,eventPage-1);events(currentData);});$("events-next")?.addEventListener("click",()=>{eventPage++;events(currentData);});
if(boot.control_enabled)document.querySelectorAll("button[data-action]").forEach(button=>button.addEventListener("click",async()=>{
 const body={action:button.dataset.action,request_id:crypto.randomUUID().replaceAll("-","")};
 if(body.action==="approve"){body.reviewer=$("reviewer-name")?.value.trim();if(!body.reviewer){text("action-feedback","请填写审核人姓名，并核对候选规则。");$("reviewer-name")?.focus();return;}}
 if(["approve","publish"].includes(body.action))body.candidate_sha256=currentWorkflow?.candidate?.sha256;
 pending.set(body.request_id,body.action);workflow(currentData);text("action-feedback","请求已提交，等待虚拟机确认…");$("action-feedback")?.classList.remove("error");
 try{const response=await fetch("/api/action",{method:"POST",headers:{"Content-Type":"application/json","X-GateGuard-Token":boot.control_token},body:JSON.stringify(body)});const result=await response.json();if(!response.ok)throw Error(result.message||result.error);}
 catch(error){pending.delete(body.request_id);workflow(currentData);text("action-feedback",error.message);$("action-feedback")?.classList.add("error");}
}));
render(boot);
let polling=false;
if(boot.live_enabled){const poll=async()=>{if(polling)return;polling=true;try{const response=await fetch("/api/run",{cache:"no-store",signal:AbortSignal.timeout(4000)});if(!response.ok)throw Error(`HTTP ${response.status}`);const data=await response.json();data.historical=false;render(data);}catch(error){text("connection-state","页面连接中断");text("protection-state","当前保护状态无法确认");text("live-message","无法取得新记录，请检查终端和虚拟机连接。");document.querySelectorAll("button[data-action]").forEach(b=>b.disabled=true);}finally{polling=false;}};setInterval(poll,1000);poll();}
