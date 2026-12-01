"use strict";
const boot = JSON.parse(document.getElementById("run-data").textContent);
const $ = id => document.getElementById(id);
const text = (id, value) => { if ($(id)) $(id).textContent = value ?? "未知"; };
const node = (tag, value, cls) => { const n=document.createElement(tag); if(value!=null)n.textContent=value; if(cls)n.className=cls; return n; };
const verdicts={allow:"允许",deny:"拒绝",would_deny:"预计拒绝",unsupported:"未支持"};
const results={success:"成功",failed:"失败",unknown:"未知"};
const modes={enforcing:"限权中",permissive:"控制组：仅记录",learning:"学习/仅记录",unknown:"未知"};
function chart(values) {
 const points=(values||[]).filter(x=>Number.isFinite(x.voltage_v)).slice(-60);
 const svg=$("sample-chart"), ns="http://www.w3.org/2000/svg"; svg.replaceChildren();
 if(!points.length){ const t=document.createElementNS(ns,"text"); t.setAttribute("x",20); t.setAttribute("y",90); t.textContent="等待真实采集进程产生记录"; svg.append(t); text("sample-count","暂无样本"); return; }
 const min=Math.min(...points.map(x=>x.voltage_v))-.3,max=Math.max(...points.map(x=>x.voltage_v))+.3;
 for(let i=0;i<4;i++){const line=document.createElementNS(ns,"line"); for(const [k,v] of Object.entries({x1:35,x2:670,y1:20+i*40,y2:20+i*40,stroke:"#edf1f7"}))line.setAttribute(k,v); svg.append(line);}
 const coords=points.map((p,i)=>[35+i*630/Math.max(1,points.length-1),145-(p.voltage_v-min)/(max-min)*120]);
 const area=document.createElementNS(ns,"path"); area.setAttribute("d",`M 35 155 L ${coords.map(x=>x.join(" ")).join(" L ")} L ${coords.at(-1)[0]} 155 Z`); area.setAttribute("fill","#edf4ff"); svg.append(area);
 const curve=document.createElementNS(ns,"polyline"); for(const [k,v] of Object.entries({points:coords.map(x=>x.join(",")).join(" "),fill:"none",stroke:"#4285e8","stroke-width":2.5}))curve.setAttribute(k,v); svg.append(curve);
 text("sample-count",`${points.length} 条近期采样 · 最近 ${points.at(-1).voltage_v.toFixed(2)} V`);
}
function filterRows(){ const value=$("resource-filter").value; document.querySelectorAll("tr[data-resource]").forEach(row=>row.hidden=!!value&&row.dataset.resource!==value); }
$("resource-filter").addEventListener("change",filterRows);
function eventRows(data){
 const outcomes=new Map((data.outcomes||[]).map(o=>[o.operation_id,o]));
 const decisions=new Map((data.decisions||[]).map(d=>[d.event_id,d]));
 const body=$("event-rows"); body.replaceChildren();
 for(const event of [...(data.events||[])].slice(-150).reverse()){
  const tr=node("tr");tr.dataset.resource=event.resource_id||"";
  tr.append(node("td",event.ts,"mono")); const file=node("td");file.append(node("code",event.path||"路径未知"));tr.append(file,node("td",event.operation));
  const outcome=outcomes.get(event.operation_id); const actual=outcome||event;
  tr.append(node("td",`${results[actual.result]||actual.result}${actual.errno?` (errno=${actual.errno})`:""}`));
  const d=decisions.get(event.event_id), decision=node("td");decision.append(node("span",d?(verdicts[d.verdict]||d.verdict):"未提供",`badge ${d&&d.enforced&&d.verdict==="deny"?"red":"blue"}`));tr.append(decision,node("td",d&&d.enforced?"是":"否 / 未确认"));body.append(tr);
 }
 if(!body.children.length){const td=node("td","等待访问记录","empty");td.colSpan=6;const tr=node("tr");tr.append(td);body.append(tr);} filterRows();
}
function recovery(data){
 const report=data.recovery, incident=data.incident;
 text("recovery-state",report?({restored:"已恢复",failed:"失败",incomplete:"未完成"}[report.outcome]||report.outcome):incident?incident.state:"尚未执行");
 const states=new Set((incident?.history||[]).map(h=>h.to));
 const items=[["隔离留证","evidence_saved"],["确认退出","stopped"],["恢复文件","verifying"],["重建保护","verifying"],["重新采样","restored"]];
 const steps=$("recovery-steps");steps.replaceChildren();
 for(const [name,state] of items){const done=states.has(state)||report?.outcome==="restored",div=node("div");div.append(node("span",done?"✓":steps.children.length+1,done?"step-done":""),node("b",name),node("small",done?"已核验":"等待执行"));steps.append(div);}
 const metrics=$("recovery-metrics"); metrics.replaceChildren();
 if(report)for(const [label,key,unit] of [["恢复耗时","rto_ms","ms"],["恢复点差距","rpo_ms","ms"],["正常记录损失","lost_legitimate_records","条"]]){const d=node("div",label);d.append(node("strong",report[key]==null?"未知":`${report[key]} ${unit}`));metrics.append(d);}
 text("recovery-proof",report?JSON.stringify(report,null,2):"暂无恢复报告");
 text("recovery-note",data.runtime?.pace_seconds?"恢复耗时包含演示停顿，仅用于展示流程，不作为性能结论。":"未执行和未知项目不会显示为成功或 0。");
}
let currentWorkflow=null;
function workflow(data){
 currentWorkflow=data.workflow;
 if(!$("workflow-panel"))return;
 const flow=data.workflow, names={collecting:"正在收集真实正常记录",awaiting_review:"等待组长审核候选规则",awaiting_publish:"已审核，等待发布",testing:"正在进行真实限权验证",awaiting_recovery:"验证通过，等待恢复演示",recovering:"正在执行停服恢复",monitoring:"恢复通过，正在持续采样",completed:"本次完整流程已结束",stopped:"本次实验已停止",failed:"实验失败，请查看错误"};
 text("workflow-phase",names[flow?.phase]||"正在准备会话");
 document.querySelectorAll("button[data-action]").forEach(b=>b.disabled=!(flow?.allowed_actions||[]).includes(b.dataset.action));
 const candidate=flow?.candidate; if(candidate){
  text("candidate-hash",`本次候选 SHA256：${candidate.sha256}`);
  const box=$("candidate-summary");box.replaceChildren();
  for(const rule of candidate.rules){const line=node("p",`${rule.resource.resource_id}/${rule.resource.relative_path}：${rule.actions.join(" / ")}（${rule.support_count} 条来源）`);box.append(line);}
  box.append(node("p",`正常验证覆盖：${(candidate.validation.coverage*100).toFixed(0)}%；独立测试记录尚未用于规则生成。`));
  text("candidate-proof",JSON.stringify(candidate,null,2));
 }
 const last=flow?.receipts?.at(-1);if(last)text("action-feedback",`${last.action}：${last.message}`);
}
if(boot.control_enabled){document.querySelectorAll("button[data-action]").forEach(button=>button.addEventListener("click",async()=>{
 const body={action:button.dataset.action,request_id:crypto.randomUUID().replaceAll("-","")};
 if(body.action==="approve"){body.reviewer=$("reviewer-name").value.trim();if(!body.reviewer){text("action-feedback","请填写审核人并核对候选规则");return;}}
 if(["approve","publish"].includes(body.action))body.candidate_sha256=currentWorkflow?.candidate?.sha256;
 button.disabled=true;
 try{const response=await fetch("/api/action",{method:"POST",headers:{"Content-Type":"application/json","X-GateGuard-Token":boot.control_token},body:JSON.stringify(body)});const result=await response.json();if(!response.ok)throw Error(result.message||result.error);text("action-feedback","请求已提交，等待虚拟机确认");}catch(error){text("action-feedback",error.message);}
}));}
function render(data){
 const r=data.runtime;
 if(r){
  $("live-panel").hidden=false;
  const states={connecting:"正在连接",running:"实时连接中",completed:"实验已结束",failed:"实验失败",disconnected:"连接中断",stopped:"实验已停止"};
  text("connection-state",states[r.state]||r.state);text("protection-state",r.state==="running"&&r.active===true?"内核保护正在生效":r.active===false?"实验保护未开启 / 已卸载":"当前保护状态无法确认");
  text("live-message",r.message);text("live-samples",r.sample_count||0);text("live-operations",r.operation_count||0);text("live-updated",r.received_at||r.updated_at);
  const list=$("live-timeline");list.replaceChildren();for(const item of (r.timeline||[]).slice(-8).reverse()){const li=node("li");li.append(node("time",item.ts?.slice(11,19)),node("span",item.message));list.append(li);}
 }
 text("blocked-count",r?.blocked_count??(data.decisions||[]).filter(d=>d.enforced===true&&d.verdict==="deny").length);
 text("event-count",r?.event_count??(data.events||[]).length);text("service-name",data.target?.service_id||"未登记");text("instance-name",data.target?.instance_id||"暂无实例");
 text("run-mode",modes[data.metadata?.mode]||data.metadata?.mode||"未知");text("gateway-health",({healthy:"正常采集",unhealthy:"异常",degraded:"待检查"}[data.gateway_health?.status])||"尚未检查");
 text("profile-status",data.profile?.status==="approved"?"已批准的实验规则":data.profile?.status||"未加载");text("rule-count",`${(data.rules||[]).length} 条`);
 text("checksum-state",({ok:"已通过",collecting:"采集中",pending_download:"待下载核验",failed:"校验失败"}[data.checksums?.status])||"待核验");
 document.querySelectorAll("[data-rules]").forEach(box=>{box.replaceChildren();const rules=(data.rules||[]).filter(rule=>rule.resource.resource_id===box.dataset.rules);for(const rule of rules){const d=node("div",rule.resource.relative_path);d.append(node("b",rule.actions.join(" / ")));box.append(d);}if(!rules.length)box.append(node("span","无允许规则"));});
 text("checksum-count",`${data.checksums?.checked||0} 项文件校验`);text("evidence-status",data.checksums?.status||"未知");
 $("checksum-state").className=data.checksums?.status==="ok"?"green":"amber";
 for(const [id,value] of [["target-proof",data.target],["rules-proof",data.rules],["initial-proof",data.initial],["final-proof",data.final]])text(id,JSON.stringify(value||{},null,2));
 chart(data.telemetry);eventRows(data);recovery(data);workflow(data);
}
render(boot);
let busy=false;
if(boot.live_enabled){
 const poll=async()=>{if(busy)return;busy=true;try{const response=await fetch("/api/run",{cache:"no-store",signal:AbortSignal.timeout(4000)});if(!response.ok)throw Error(`HTTP ${response.status}`);render(await response.json());}catch(error){text("connection-state","页面连接中断");text("protection-state","当前保护状态无法确认");text("live-message","无法取得新记录；保留最后收到的内容，请检查终端和虚拟机连接。");}finally{busy=false;}};
 setInterval(poll,1000);poll();
}
