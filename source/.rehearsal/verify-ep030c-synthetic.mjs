import assert from 'node:assert/strict'
import { mkdir,writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
export async function verifyEp025a(page,host,root,account,role) {
  const dir=fileURLToPath(new URL('./ep030d-'+(process.env.EP030D_PHASE ?? 'after')+'/',import.meta.url))
  await mkdir(dir,{recursive:true})
  const routes=role==='teacher'?[['dashboard',''],['course','/offerings/'+account.offering],
    ['learner','/offerings/'+account.offering+'/learners/'+account.enrollment],['support-history','/offerings/'+account.support_offering+'/learners/'+account.support_enrollment+'?view=support']]:
    [['dashboard',''],['course','/offerings/'+account.offering],['goals','/goals'],['messages','/teacher-messages']]
  const measured=[]
  for(const [name,path] of routes){
    const api=[]
    const observed = async request => {
      if (!request.url().startsWith(host+'/api/')) return
      const response = await request.response()
      if (response) api.push({
        path:new URL(request.url()).pathname,status:response.status(),ms:Math.round(request.timing().responseEnd),
        server_timing:response.headers()['server-timing'] ?? null})
    }
    page.on('requestfinished',observed)
    const start=performance.now()
    await page.goto(host+root+path,{waitUntil:'domcontentloaded',timeout:90000})
    await page.locator('main h1').first().waitFor()
    const heading_ms=Math.round(performance.now()-start)
    await page.waitForLoadState('networkidle')
    measured.push({route:name,heading_ms,idle_ms:Math.round(performance.now()-start),api,
      resources:await page.evaluate(()=>performance.getEntriesByType('resource').length)})
    page.off('requestfinished',observed)
    if(name==='support-history'){
      await page.getByText('Subsequent performance',{exact:true}).waitFor()
      await page.getByText(/Before the most recent plan 70(?:\.0+)?% · later 85(?:\.0+)?%/).waitFor()
    }
    if(name==='messages'){
      await page.getByText(/Review one missed quiz problem/).waitFor()
    }
    if(name==='goals'){
      await page.getByText('Target reachable',{exact:true}).first().waitFor({timeout:90000})
      await capture('goals-reachable')
      const target=page.getByRole('spinbutton',{name:'Target grade'})
      await target.fill('95')
      await page.getByText('Unreachable',{exact:true}).first().waitFor({timeout:90000})
      await capture('goals-unreachable')
      await target.fill('80')
      await page.getByText('Target reachable',{exact:true}).first().waitFor({timeout:90000})
      if (!process.env.EP030D_PROFILE_ONLY) {
        const input=page.getByRole('spinbutton',{name:'Individual schema project assumed mark'})
        const marksRequest=page.waitForResponse(r=>r.url().endsWith('/calculate/') && r.request().method()==='POST' &&
          Object.values(r.request().postDataJSON()?.marks ?? {}).some(mark=>Number(mark)===40),{timeout:90000})
        await input.fill('40')
        const adjusted=await marksRequest
        assert.equal(adjusted.status(),200)
        const adjustedData=await adjusted.json()
        await writeFile(join(dir,'student-what-if.json'),JSON.stringify(adjustedData,null,2))
        await page.getByRole('button',{name:'Reset marks',exact:true}).waitFor()
        await capture('goals-what-if')
        await page.getByRole('button',{name:'Reset marks',exact:true}).click()
        const type=page.getByLabel('Target type')
        for(const kind of ['semester','cumulative']){
          const pending=page.waitForResponse(r=>r.url().endsWith('/calculate/') &&
            r.request().method()==='POST' && r.request().postDataJSON()?.target?.kind===kind,{timeout:90000})
          await type.selectOption(kind)
          const result=await pending
          assert.equal(result.status(),200)
          const calculation=await result.json()
          assert.notEqual((calculation.plan ?? calculation).state,'unavailable')
          await page.getByText('Target feasibility',{exact:true}).waitFor({timeout:90000})
          await capture('goals-'+kind)
        }
        await type.selectOption('course')
      }
    }
    await capture(name)
    if(name==='learner'){
      const nav=page.getByRole('navigation',{name:'Learner report sections'})
      for(const section of ['Evidence','Guidance','Support','Overview']){
        await nav.getByRole('link',{name:section,exact:true}).click()
        assert.equal(await nav.getByRole('link',{name:section,exact:true}).getAttribute('aria-current'),'page')
      }
      await page.getByRole('link',{name:'Ask about this learner',exact:true}).click()
    }
  }
  if(process.env.EP030D_PROFILE_ONLY){
    await writeFile(join(dir,role+'.json'),JSON.stringify({measured},null,2))
    return
  }
  await page.goto(host+root+'/academic-assistant?offering='+account.offering+(role==='teacher'?'&learner='+account.enrollment:''))
  const box=page.getByRole('textbox',{name:'Ask an academic question'})
  const question=role==='teacher'?'How is Ayla performing, what should I be concerned about, and how can I help her improve?' : process.env.EP030D_STUDY ? 'What should I study next in Database Systems?' : 'Can I get 80% in Database Systems?'
  await box.fill(question)
  const pending=page.waitForResponse(r=>r.url().endsWith('/academic-assistant/')&&r.request().method()==='POST',{timeout:90000})
  const start=performance.now()
  await box.press('Enter')
  const response=await pending
  assert.equal(response.status(),200)
  const {continuation,...answer}=await response.json()
  if(role==='teacher') assert(answer.intro.includes('Ayla'))
  await page.locator('.v3a-intro').last().waitFor()
  await capture('assistant')
  await writeFile(join(dir,role+'.json'),JSON.stringify({measured,question,elapsed_ms:Math.round(performance.now()-start),answer},null,2))
  async function capture(name){
    for(const [device,width,height] of [['desktop',1440,900],['tablet',768,1024],['mobile',390,844]]){
      await page.setViewportSize({width,height})
      await page.screenshot({path:join(dir,role+'-'+name+'-'+device+'.png')})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2))
    }
  }
}
