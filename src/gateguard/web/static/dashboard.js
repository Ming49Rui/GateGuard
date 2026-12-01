"use strict";
const data = JSON.parse(document.getElementById("run-data").textContent);
document.getElementById("blocked-count").textContent = data.decisions.filter(d => d.enforced === true && d.verdict === "deny").length;
document.getElementById("resource-filter").addEventListener("change", event => {
  document.querySelectorAll("tr[data-resource]").forEach(row => {row.hidden = !!event.target.value && row.dataset.resource !== event.target.value;});
});
const points = data.telemetry.filter(x => Number.isFinite(x.voltage_v));
if (points.length) {
  const svg = document.getElementById("sample-chart"), ns = "http://www.w3.org/2000/svg";
  svg.replaceChildren();
  const min = Math.min(...points.map(x => x.voltage_v)) - .3, max = Math.max(...points.map(x => x.voltage_v)) + .3;
  for (let i=0;i<4;i++) {const line=document.createElementNS(ns,"line");line.setAttribute("x1",35);line.setAttribute("x2",670);line.setAttribute("y1",20+i*40);line.setAttribute("y2",20+i*40);line.setAttribute("stroke","#edf1f7");svg.append(line);}
  const coords=points.map((p,i)=>[35+i*630/Math.max(1,points.length-1),145-(p.voltage_v-min)/(max-min)*120]);
  const area=document.createElementNS(ns,"path");area.setAttribute("d",`M 35 155 L ${coords.map(x=>x.join(" ")).join(" L ")} L ${coords.at(-1)[0]} 155 Z`);area.setAttribute("fill","#edf4ff");svg.append(area);
  const curve=document.createElementNS(ns,"polyline");curve.setAttribute("points",coords.map(x=>x.join(",")).join(" "));curve.setAttribute("fill","none");curve.setAttribute("stroke","#4285e8");curve.setAttribute("stroke-width","2.5");svg.append(curve);
  document.getElementById("sample-count").textContent=`${points.length} 条记录 · 最近 ${points.at(-1).voltage_v.toFixed(2)} V`;
}
