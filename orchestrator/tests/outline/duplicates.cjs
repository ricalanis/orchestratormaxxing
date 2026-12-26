'use strict';
const fs=require('fs'),path=require('path');
const {installHost}=require('./fake-host.cjs'),{installCapture}=require('./capture-host.cjs'),{installBatches}=require('./batch-host.cjs');
module.exports=async({browser,step,assert})=>{
 const web=path.resolve(__dirname,'../../dashboard/outline/web');
 const open=async()=>{
  const data=JSON.parse(fs.readFileSync(path.join(__dirname,'data.json'))),c=data.contexts[0];
  c.topics=[{id:'dup-a',name:'Duplicado'},{id:'dup-b',name:'Duplicado'},{id:'dup-a',name:'Duplicado'}];
  c.projects.push({...c.projects[0]});
  data.contexts[1].label=c.label;
  data.contexts[1].topics=[{id:'foreign',name:'Solo otro contexto'}];
  for(const h of ['today','week','next','later'])for(const t of c.horizons[h])t.topic_id=null;
  c.horizons.week[0].topic_id='dup-a';c.horizons.week[0].status='ready';
  const context=await browser.newContext({viewport:{width:560,height:1000}}),page=await context.newPage();page.setDefaultTimeout(3000);
  await context.route('**/*',r=>{const u=new URL(r.request().url()),name=u.pathname==='/m'?'index.html':u.pathname.slice(3);return u.origin==='http://127.0.0.1:38802'&&['index.html','outline.js','outline.css'].includes(name)?r.fulfill({path:path.join(web,name)}):r.abort();});
  await context.addInitScript(`(${installHost})(${JSON.stringify(data)});(${installCapture})({});(${installBatches})({});`);
  await page.goto('http://127.0.0.1:38802/m');await page.locator('.row').first().waitFor();return {context,page};
 };
 const run=(name,fn)=>step('DUP',name,async()=>{const o=await open();try{await fn(o.page);}finally{await o.context.close();}});
 const capture=async p=>{await p.locator('#capture-text').fill('Informe');await p.locator('#capture-text').press('Enter');await p.locator('[data-capture="topic_id"]').waitFor();};
 await run('capture IDs unique',async p=>{await capture(p);for(const k of ['project_id','topic_id']){const ids=await p.locator(`[data-capture="${k}"] option`).evaluateAll(es=>es.map(e=>e.value));assert(ids.length===new Set(ids).size,k+' repeated');}});
 await run('capture topic name hints',async p=>{await capture(p);const names=await p.locator('[data-capture="topic_id"] option').allTextContents();assert(names.includes('Duplicado · 1 tarea')&&names.includes('Duplicado · 0 tareas'),'missing task-count hints');});
 await run('context name hints',async p=>{await capture(p);const names=await p.locator('[data-capture="context"] option').allTextContents();assert(names.length===new Set(names).size,'context labels indistinguishable');});
 await run('new task picker IDs and hints',async p=>{await p.locator('.ctx').first().locator('.band-add').click();await p.locator('[data-act="cc-pick"][data-pick="topic"]').click();const names=await p.locator('.pk li').allTextContents();assert(names.filter(n=>n.includes('Duplicado')).length===2,'repeated picker ID');assert(names.some(n=>n.includes('Duplicado · 1 tarea')),'no picker hint');});
 await run('task topic stays in context',async p=>{await p.locator('.tabs [data-h="week"]').click();await p.locator('.ctx').first().locator('.row .meta').first().click({position:{x:1,y:5}});await p.locator('[data-act="pick-topic"]').first().click();assert(!(await p.locator('.pk').innerText()).includes('Solo otro contexto'),'foreign topic offered');});
 await run('topic 409 sentence',async p=>{await p.evaluate(()=>{const base=OutlineHost.request;OutlineHost.request=(cid,q)=>q.method==='POST'&&q.path==='/api/v1/topics'?Promise.resolve({status:409,json:{detail:'Ya existe un topic con ese nombre.'}}):base(cid,q);});await p.locator('.ctx').first().locator('.band-add').click();await p.locator('[data-act="cc-pick"][data-pick="topic"]').click();await p.locator('.pk-in').fill('New name');await p.locator('.pk li').filter({hasText:'Crear topic'}).click();await p.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Ya existe un topic con ese nombre.'));});
 for(const verb of ['apply','dismiss'])for(const pos of [0,1])await run(`immediate ${verb} ${pos}`,async p=>{
  await p.locator('[data-act="batches"]').click();await p.locator('[data-batch]').first().waitFor();
  const card=p.locator('[data-batch]').nth(pos),id=await card.getAttribute('data-batch');
  await p.evaluate(()=>{const base=OutlineHost.request;OutlineHost.request=async(cid,q)=>{if(q.method==='GET'&&q.path==='/api/v1/outline')await new Promise(r=>{window.releaseSnapshot=r;});return base(cid,q);};});
  if(verb==='dismiss'){await card.locator('[data-act="batch-dismiss"]').click();await card.locator('[data-act="batch-yes"]').click();}else await card.locator('[data-act="batch-apply"]').click();
  await p.waitForFunction(()=>!!window.releaseSnapshot);
  await p.waitForFunction(()=>document.querySelectorAll('[data-batch]').length===1);
  assert(await p.locator(`[data-batch="${id}"]`).count()===0,'resolved card');
  assert((await p.locator('[data-act="batches"]').innerText()).replace(/\s/g,'')==='Lotes1','stale count');
 });
 for(const verb of ['apply','dismiss'])await run(`failed ${verb} unchanged`,async p=>{
  await p.locator('[data-act="batches"]').click();await p.locator('[data-batch]').first().waitFor();await p.evaluate(()=>__host.batchOptions.status=503);
  const c=p.locator('[data-batch]').first();if(verb==='dismiss'){await c.locator('[data-act="batch-dismiss"]').click();await c.locator('[data-act="batch-yes"]').click();}else await c.locator('[data-act="batch-apply"]').click();
  await c.getByText('No se pudo crear el lote. Reintenta.',{exact:true}).waitFor();assert(await p.locator('[data-batch]').count()===2,'lost card');assert((await p.locator('[data-act="batches"]').innerText()).replace(/\s/g,'')==='Lotes2','count changed');
 });
};
