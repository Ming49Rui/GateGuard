"use strict";
const byId=id=>document.getElementById(id);
const cell=(tag,value,cls)=>{const el=document.createElement(tag);el.textContent=value??"未知";if(cls)el.className=cls;return el;};
const phases={collecting:"采集正常记录",awaiting_review:"等待审核",awaiting_publish:"等待发布",testing:"验证中",awaiting_recovery:"等待恢复",recovering:"恢复中",monitoring:"持续采样",stopped:"已停止",completed:"已完成",failed:"失败",archived:"已归档",unknown:"状态未知"};
const date=value=>value?new Date(value).toLocaleString("zh-CN",{hour12:false}):"—";
let busy=false,pending=false,allRecords=[];
function draw(){
 const state=byId("history-state").value,query=byId("history-reviewer").value.trim();
 const rows=allRecords.filter(r=>!state||state==="current"&&r.is_current||state==="reviewed"&&r.reviewer||state==="unreviewed"&&!r.reviewer||state==="restored"&&r.recovery==="restored");
 byId("archive-total").textContent=allRecords.length;
 const body=byId("history-rows");body.replaceChildren();
 for(const record of rows){
  const row=cell("tr",""),name=cell("td","");name.append(cell("span",record.name,"history-name"));if(record.is_current)name.append(cell("span","当前","report-current"));name.append(cell("small",record.session_id,"muted mono"));
  const reviewer=cell("td",record.reviewer||"未审核");if(record.review_kind==="integration_test")reviewer.append(cell("small","集成测试审核","review-kind"));
  const status=cell("td","");status.append(cell("span",(phases[record.phase]||record.phase)+(record.state==="disconnected"?" · 连接中断":""),"badge blue"));
  row.append(name,reviewer,cell("td",date(record.reviewed_at)),status,cell("td",record.event_count??"未知"),cell("td",({restored:"已恢复",failed:"恢复失败",incomplete:"未完成"}[record.recovery])||"无恢复报告"));
  const links=cell("td",""),report=cell("a","查看报告","report-link");report.href="/experiments/"+encodeURIComponent(record.id);links.append(report);
  if(record.is_current){const current=cell("a","当前会话","saved-link");current.href="/";links.append(current);}row.append(links);body.append(row);
 }
 if(!rows.length){const td=cell("td","没有符合条件的实验记录","empty");td.colSpan=7;const row=cell("tr","");row.append(td);body.append(row);}
 byId("history-status").textContent=`共 ${rows.length} 次实验${query?` · 审核人包含“${query}”`:""} · 更新于 ${new Date().toLocaleTimeString("zh-CN")}`;
}
async function loadHistory(){
 if(busy){pending=true;return;}busy=true;
 const query=byId("history-reviewer").value.trim();
 try{const response=await fetch("/api/experiments?reviewer="+encodeURIComponent(query),{cache:"no-store",signal:AbortSignal.timeout(10000)});if(!response.ok)throw Error("读取失败：HTTP "+response.status);const data=await response.json();allRecords=data.experiments;const options=byId("reviewer-options");options.replaceChildren();for(const name of data.reviewers){const option=document.createElement("option");option.value=name;options.append(option);}draw();}
 catch(error){byId("history-status").textContent=error.message;}finally{busy=false;if(pending){pending=false;loadHistory();}}
}
let timer;byId("history-reviewer").addEventListener("input",()=>{clearTimeout(timer);timer=setTimeout(loadHistory,250);});byId("history-state").addEventListener("change",draw);byId("history-clear").addEventListener("click",()=>{byId("history-reviewer").value="";byId("history-state").value="";loadHistory();});byId("history-refresh").addEventListener("click",loadHistory);loadHistory();setInterval(loadHistory,5000);
