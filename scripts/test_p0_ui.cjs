// Run from the repository root after the frontend build. No network or live accounts.
const {chromium}=require(process.env.GG_PLAYWRIGHT || '../artifacts/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const path=require('node:path')
const dist=path.resolve('frontend/dist')
const options=['base','reload'].map((rule_id,i)=>({rule_id,stage:i?'collector':'init',subject:'collector',resource_id:'config',relative_path:i?'collector.log':'device.json',action:i?'write':'read',required:!i,advice:'scope'}))
const standard={version:'1.0',tasks:{daily:options.map(o=>({...o,grade:o.required?'required':'optional',basis:'proof'}))}}
const time=new Date().toISOString()
const review=options.map((o,i)=>({...o,id:i+1,risk:i?'medium':'low',decision:i?'omit':'grant',reason:'proof'}))
async function test(){
  const browser=await chromium.launch({channel:process.env.GG_BROWSER||'msedge',headless:true})
  try{
    const p=await browser.newPage()
    p.setDefaultTimeout(6000)
    const errors=[],calls=[]
    let admin=false, run
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',async route=>{
      const req=route.request()
      const url=new URL(req.url())
      if(url.origin!=='http://localhost')return route.abort()
      const file=url.pathname
      if(!file.startsWith('/api/')){
        const target=path.resolve(dist,file==='/'?'index.html':file.slice(1))
        if(!target.startsWith(dist+path.sep))return route.abort()
        return route.fulfill({path:target})
      }
      const body=req.postDataJSON()
      if(body)calls.push({file,body})
      const user=admin?{id:2,role:'superooter',username:'chief'}:{id:1,role:'rooter',username:'op'}
      const reply=json=>route.fulfill({json})
      if(file==='/api/session')return reply({user:{...user,services:['collector']},mode:'linux',csrf:'test'})
      if(file==='/api/standards')return reply({active:standard,catalog:options,versions:[{version:'1.0',standard,actor:'system',created_at:time}]})
      if(file==='/api/runs'&&!body)return reply({runs:run?(admin?[{...run,id:'second',applicant:'op2',dataset:'kelmarsh'},run]:[run]):[],viewer_id:user.id,mode:'linux'})
      if(file==='/api/runs')run={id:'demo',mode:'linux',events:[],phase:'awaiting_submit',applicant:'op',...body,options,rules:options,local_ids:['base'],local_review:review,standard,basis:{source:'trial',counts:{base:1,reload:2}},created_at:time,updated_at:time,telemetry:[],allowed_actions:['submit','stop'],candidate_sha256:'a'.repeat(64)}
      if(file.includes('advisor/'))run.advice={model:'demo',ts:time,proposed_ids:['base','reload'],items:review.map(x=>({...x,decision:'grant',suggestion:'model suggestion'}))}
      if(file.endsWith('submit')){
        delete run.advice
        Object.assign(run,{phase:'awaiting_review',allowed_actions:['approve','reject','stop'],submitted_rules:options.filter(o=>body.selected.includes(o.rule_id)),rules:options.filter(o=>body.selected.includes(o.rule_id))})
      }
      if(file.endsWith('approve'))Object.assign(run,{phase:'awaiting_publish',allowed_actions:['publish','stop'],reviewer:'chief',rules:[options[0]]})
      if(file.endsWith('publish'))Object.assign(run,{phase:'completed',allowed_actions:[],diagnostic:{pid:123,before:'denied',during:'allowed',after:'denied',held:'allowed'},telemetry:[{source_time:time,oil_temperature:33}]})
      return reply({run})
    })
    const click=s=>p.getByRole('button',{name:s}).first().click()
    const confirm=()=>p.locator('.el-message-box__btns button').last().click()
    const check=async()=>{for(const key of ['base','reload'])await p.getByLabel('核对 '+key).check()}
    await p.goto('http://localhost/#/standards')
    await p.getByText('device.json').first().waitFor()
    await p.goto('http://localhost/#/experiment')
    await click('ETT')
    await click('异常复核')
    await click('开始实验')
    await confirm()
    const readChoice=p.getByLabel('授权操作 base'),writeChoice=p.getByLabel('授权操作 reload')
    assert.deepEqual(await readChoice.locator('option').allTextContents(),['授权读取','授权写入（超出标准）','不授权'])
    assert.deepEqual(await writeChoice.locator('option').allTextContents(),['授权读取（超出标准）','授权写入','不授权'])
    assert(await readChoice.locator('option[value=write]').isDisabled())
    assert(await writeChoice.locator('option[value=read]').isDisabled())
    await writeChoice.selectOption('write')
    assert.equal(await writeChoice.inputValue(),'write')
    await writeChoice.selectOption('omit')
    await click('DeepSeek')
    await confirm()
    await p.getByRole('button',{name:'采纳建议'}).last().click()
    await p.getByLabel('授权操作 base').selectOption('omit')
    assert.equal(await p.getByLabel('授权操作 base').inputValue(),'omit')
    await p.getByText('已取消 1 项必要权限').waitFor()
    await check()
    await p.locator('textarea').fill('confirm grant')
    await click('提交审核')
    await confirm()
    await p.waitForFunction(()=>!document.querySelector('textarea'))
    assert(!await p.getByText('model suggestion').count())
    admin=true
    await p.reload()
    await p.goto('http://localhost/#/review')
    assert.equal(await p.locator('input[type=radio][name=review-experiment]').count(),2)
    await p.getByLabel('申请人筛选').selectOption('op2')
    assert.equal(await p.locator('input[type=radio][name=review-experiment]').count(),1)
    await p.getByLabel('选择实验 second').check()
    assert((await p.getByRole('link',{name:'审核选中实验'}).getAttribute('href')).includes('second'))
    await p.getByLabel('申请人筛选').selectOption('op')
    await p.getByLabel('选择实验 demo').check()
    await p.getByRole('link',{name:'审核选中实验'}).click()
    await p.getByLabel('授权操作 base').selectOption('read')
    await p.getByLabel('授权操作 reload').selectOption('omit')
    await check()
    await p.locator('textarea').fill('revert optional')
    await click('审核通过')
    await confirm()
    await click('发布策略')
    await confirm()
    await p.getByText('诊断权限验证').waitFor()
    assert.deepEqual(errors,[])
    assert.equal(calls.filter(x=>x.file.includes('advisor')).length,1)
    assert.deepEqual(calls[0].body,{service:'power',dataset:'ett',task:'diagnose'})
    assert.deepEqual(calls.find(x=>x.file.endsWith('submit')).body.selected,['reload'])
    assert.deepEqual(calls.find(x=>x.file.endsWith('approve')).body.selected,['base'])
    console.log('PASS read/write/no-authorization dropdown with unsupported actions disabled, required permission editing, AI review, multi-applicant approval selection, admin correction, publication')
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
