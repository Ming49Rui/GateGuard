<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage } from './elements'
import { useSession, confirmAction } from './store'
const store=useSession()
type Config={configured:boolean;model:string;models:string[]}
const cfg=ref<Config>(), key=ref(''), selected=ref('')
async function load(data?:object){
  cfg.value=await store.api<Config>('advisor',data)
  selected.value=cfg.value.model
}
onMounted(()=>load().catch(()=>{}))
async function update(clear=false){
  if(clear && !await confirmAction('移除密钥','移除后仍可使用本地核对和人工审批。')) return
  await store.mutate(async()=>{
    try {
      await load(clear?{clear:true}:{model:selected.value,key:key.value.trim()})
      ElMessage.success(clear?'密钥已移除':'配置已保存，尚未调用模型')
    } finally { key.value='' }
  })
}
async function test(){
  if(!await confirmAction('测试连接','向 DeepSeek 发送一条示例权限，可能产生费用。')) return
  await store.mutate(async()=>{
    const r=await store.api<{elapsed_ms:number}>('advisor/test',{})
    ElMessage.success('回答格式验证通过 · '+r.elapsed_ms+' ms')
  })
}
</script>
<template>
  <article v-if="cfg">
    <div class="row"><h3>DeepSeek 权限复核</h3>
      <span class="tag" :class="{green:cfg.configured}">{{cfg.configured?cfg.model+' · 已配置':'仅本地核对'}}</span>
    </div>
    <p>密钥保存在服务端受限文件中。保存后不会自动发送数据。切换模型时请重新输入密钥。</p>
    <div class="controls">
      <select aria-label="模型" v-model="selected"><option v-for="m in cfg.models" :key="m">{{m}}</option></select>
      <input type="password" aria-label="API Key" autocomplete="off" placeholder="输入 API Key" v-model="key">
      <button class="primary" :disabled="store.busy||!key.trim()" @click="update()">保存配置</button>
      <button :disabled="store.busy||!cfg.configured" @click="test()">测试连接</button>
      <button class="danger" :disabled="store.busy||!cfg.configured" @click="update(true)">移除密钥</button>
    </div>
  </article>
</template>
