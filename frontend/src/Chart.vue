<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { use, init, type ECharts } from 'echarts/core'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { LineChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import { date, type Run } from './store'
import { ChartNoAxesCombined } from 'lucide-vue-next'
use([GridComponent,TooltipComponent,LegendComponent,LineChart,CanvasRenderer])
const props = defineProps<{run?:Run; monitor?:boolean}>()
const node = ref<HTMLElement>()
let chart:ECharts|undefined
const observer = new ResizeObserver(()=>chart?.resize())
function draw() {
  const rows=props.run?.telemetry.slice(-100) || []
  const source=props.run?.dataset
  const oil=source==='ett'
  const measured=oil||source==='kelmarsh'||source==='uci235'
  if (!rows.length || !node.value) return
  if (!chart) {
    chart = init(node.value)
    observer.observe(node.value)
  }
  const dark=props.monitor
  const stroke=dark?'#91a9c5':'#8695aa'
  const grid=dark?'#28405b':'#e3eafa'
  chart.setOption({
    animation:false, color:dark?['#46d6ff','#58e3ae']:['#2467ef','#06aa9e'],
    tooltip:{trigger:'axis',renderMode:'richText',confine:true}, legend:{show:!measured||(!dark&&source==='uci235'),top:6,icon:'circle',textStyle:{color:dark?'#bad0ed':'#5d6e85'}},
    grid:{left:6,right:dark?16:6,top:dark&&measured?15:52,bottom:7,containLabel:true},
    xAxis:{type:'category',boundaryGap:false,data:rows.map(r=>measured?(r.source_time||r.ts||'').slice(11,16):date(r.ts||r.source_time||'',true)),axisTick:{show:false},axisLine:{show:false},axisLabel:{color:stroke,hideOverlap:true}},
    yAxis:(measured?[0]:[0,1]).map(i=>({type:'value',scale:!measured,axisLabel:{color:stroke},splitLine:{show:!i,lineStyle:{color:grid,type:'dashed'}}})),
    series:measured?[
      {type:'line',name:oil?'油温 (原始值)':'平均有功功率 (kW)',areaStyle:dark?{color:{type:'linear',x:0,x2:0,y:0,y2:1,
        colorStops:[{offset:0,color:'#26baff80'},{offset:1,color:'#1478ed07'}]}}:{opacity:.08},
        lineStyle:dark?{width:2.2,shadowColor:'#1895f6',shadowBlur:5}:{},symbol:dark&&rows.length===1?'circle':'none',data:rows.map(r=>oil?r.oil_temperature:r.active_power_kw)},
      {type:'line',name:'演示阈值 (kW)',lineStyle:{type:'dashed'},color:dark?'#df9f59':'#da871b',symbol:'none',data:source==='uci235'?rows.map(()=>3):[]}
    ]:['电压 (V)','电流 (A)'].map((name,i)=>({type:'line',name,yAxisIndex:i,areaStyle:{opacity:.055},symbolSize:6,data:rows.map(r=>i?r.current_a:r.voltage_v)})),
  },true)
}
onMounted(draw)
watch(()=>props.run,draw,{flush:'post'})
onBeforeUnmount(()=>{ observer.disconnect(); chart?.dispose() })
</script>
<template>
  <article :class="{'monitor-panel':monitor,'monitor-chart':monitor}">
    <div v-if="monitor" class="pane-title">
      <ChartNoAxesCombined/><h3>{{run?.dataset==='ett'?'油温 · 原始值':run?.dataset==='kelmarsh'?'风机有功功率 · kW':run?.dataset==='uci235'?'功率曲线':'电力采样'}}</h3>
      <template v-if="run?.dataset==='uci235'">
        <small>kW · 15 分钟均值 · CET</small><span class="threshold">演示阈值 3 kW</span>
      </template>
    </div>
    <div v-else class="row"><h3>电力采样</h3><small>{{run?.dataset==='uci235'?'实测回放 · CET · 15 分钟均值':run?.dataset==='ett'?'变压器油温':run?.dataset==='kelmarsh'?'风机有功功率':'合成输入 · 最近 60 条以内'}}</small></div>
    <div v-show="run?.telemetry.length" ref="node" :style="{height:monitor?'var(--plot)':'225px'}"></div>
    <div v-if="!run?.telemetry.length" class="empty">暂无采样数据</div>
  </article>
</template>
