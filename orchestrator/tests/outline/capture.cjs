'use strict';
const fs=require('fs'),path=require('path');
const {installHost}=require('./fake-host.cjs'),{installCapture}=require('./capture-host.cjs');
module.exports=async({browser,step,assert})=>{
 const web=path.resolve(__dirname,'../../dashboard/outline/web'),dataset=JSON.parse(fs.readFileSync(path.join(__dirname,'data.json')));
 const evidence=process.env.OUTLINE_EVIDENCE;
 const open=async(options={})=>{
  const context=await browser.newContext({viewport:{width:options.width||560,height:1000},colorScheme:options.scheme||'light'}),page=await context.newPage();page.setDefaultTimeout(2000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await context.route('**/*',route=>{const u=new URL(route.request().url()),name=u.pathname==='/m'?'index.html':u.pathname.slice(3);return u.origin==='http://127.0.0.1:38802'&&['index.html','outline.js','outline.css'].includes(name)?route.fulfill({path:path.join(web,name)}):route.abort();});
  const data=structuredClone(dataset);if(options.singleContext)data.contexts=data.contexts.slice(0,1);
  await context.addInitScript(`(${installHost})(${JSON.stringify(data)});(${installCapture})(${JSON.stringify(options)});`);
  await page.goto('http://127.0.0.1:38802/m');await page.waitForSelector('.row');
  return {context,page,errors};
 };
 const run=(name,opts,fn)=>step('CAP',name,async()=>{const o=await open(opts);try{await fn(o.page);assert(!o.errors.length,o.errors.join());}finally{await o.context.close();}});
 const start=async p=>{await p.locator('#capture-text').fill('Preparar informe');await p.locator('#capture-text').press('Enter');await p.locator('[data-capture="title"]').waitFor();};
 await run('peer limit ten',{manyExamples:true},async p=>{
  await start(p);const q=await p.evaluate(()=>window.__host.captureCalls[0]);
  const peer=await p.evaluate(()=>window.__host.similarCalls[0]);
  assert(peer.body.limit===10,'peer limit must be ten');
  assert(q.body.examples.length===10,'send only ten peer examples');
 });
 await run('single context no peer',{singleContext:true},async p=>{
  await start(p);const q=await p.evaluate(()=>window.__host.captureCalls[0]);
  assert(await p.evaluate(()=>window.__host.similarCalls.length)===0,'unexpected peer request');
  assert(q.body.own_context===dataset.contexts[0].id,'own context missing');
  assert(q.body.examples.length===0,'unexpected examples');
 });
 await run('peer similarity uses host',{},async p=>{
  await start(p);const q=await p.evaluate(()=>window.__host.captureCalls[0]);
  const peer=await p.evaluate(()=>window.__host.similarCalls[0]);
  assert(peer.cid===dataset.contexts[1].id&&peer.body.text==='Preparar informe','peer route');
  assert(q.body.examples.length===1&&q.body.examples[0].title==='Peer example','examples');
  assert(q.body.examples[0].context===peer.cid,'example context');
  assert(q.body.contexts[1].projects[0].description==='Peer description','description');
 });
 await run('peer failure keeps capture',{similarFail:true},async p=>{await start(p);assert(await p.evaluate(()=>window.__host.captureCalls.length)===1,'capture missing');});
 await run('peer timeout keeps capture',{similarDelay:true},async p=>{
  await p.clock.install();await p.locator('#capture-text').fill('Preparar informe');
  await p.locator('#capture-text').press('Enter');await p.clock.fastForward(2100);
  await p.locator('[data-capture="title"]').waitFor();
  assert(await p.evaluate(()=>window.__host.captureCalls.length)===1,'capture missing');
 });
 for(const width of [390,560,1100])await run(`polish layout ${width}`,{width},async p=>{
  await start(p);
  const sizes=await p.evaluate(()=>{
   const box=k=>document.querySelector(`[data-capture="${k}"]`).getBoundingClientRect();
   return {height:document.querySelector('#capture-card').getBoundingClientRect().height,tops:['context','project_id','topic_id'].map(k=>box(k).top),overflow:document.documentElement.scrollWidth>innerWidth};
  });
  fs.writeFileSync(path.join(evidence,`layout-${width}.json`),JSON.stringify(sizes,null,2));
  assert(!sizes.overflow,'horizontal overflow');
  if(width>=560)assert(Math.max(...sizes.tops)-Math.min(...sizes.tops)<1,'selects not on same row');
  if(width===560)assert(sizes.height<460,'card height '+sizes.height);
 });
 await run('polish labels and star button',{},async p=>{
  await start(p);
  assert(await p.locator('[data-capture-field="topic_id"] .flab').textContent()==='Topic · Revisar','Topic label');
  const star=p.locator('[data-capture-action="star"]');
  assert(await star.evaluate(e=>e.tagName==='BUTTON'&&e.classList.contains('fbtn')&&!e.closest('.f')),'star is still a field');
  assert(await star.getAttribute('aria-pressed')==='false','initial star');
  await star.click();assert(await star.getAttribute('aria-pressed')==='true','pressed star');
  assert(await star.textContent()==='Quitar estrella','star text');
 });
 await run('polish full Tab order and empty steps',{},async p=>{
  await start(p);
  await p.locator('[data-capture="context"]').focus();
  const full=[];
  for(let i=0;i<30;i++){
   const key=await p.evaluate(()=>{const e=document.activeElement;return e.dataset.capture??(e.dataset.captureStep!==undefined?'step:'+e.dataset.captureStep:e.dataset.captureRemove!==undefined?'remove:'+e.dataset.captureRemove:e.dataset.captureAction??null);});
   if(key&&full.at(-1)!==key)full.push(key);
   if(key==='cancel')break;
   await p.keyboard.press('Tab');
  }
  assert(full.join()==='context,project_id,topic_id,title,description,step:0,remove:0,step:1,remove:1,add,due_date,horizon,star,create,cancel','full Tab order '+full);
  await p.locator('[data-capture-remove="1"]').click();await p.locator('[data-capture-remove="0"]').click();
  assert(await p.locator('#capture-checklist').count()===0,'empty steps block');
  await p.locator('[data-capture="context"]').focus();
  const actual=[];
  for(let i=0;i<25;i++){
   const key=await p.evaluate(()=>{const e=document.activeElement;return e.dataset.capture||e.dataset.captureAction||null;});
   if(key&&actual.at(-1)!==key)actual.push(key);
   if(key==='cancel')break;
   await p.keyboard.press('Tab');
  }
  assert(actual.join()==='context,project_id,topic_id,title,description,add,due_date,horizon,star,create,cancel','Tab order '+actual);
 });
 await run('polish description grows',{},async p=>{
  await start(p);const desc=p.locator('[data-capture="description"]');
  assert(await desc.getAttribute('rows')==='3','description rows');
  const before=await desc.evaluate(e=>e.clientHeight);
  await desc.fill('one\ntwo\nthree\nfour\nfive\nsix');
  assert(await desc.evaluate(e=>e.clientHeight)>before,'description did not grow');
 });
 await run('session visibility',{},async p=>assert(await p.locator('#capture-text').count()===1,'capture missing'));
 await run('read only hidden',{writable:false},async p=>assert(await p.locator('#capture-text').count()===0,'capture visible'));
 await run('c, multiline, Escape retains text',{},async p=>{await p.locator('body').click({position:{x:1,y:1}});await p.keyboard.press('c');assert(await p.locator('#capture-text').evaluate(e=>e===document.activeElement),'c focus');await p.keyboard.type('uno');await p.keyboard.press('Shift+Enter');await p.keyboard.type('dos');await p.keyboard.press('Escape');assert(await p.locator('#capture-text').inputValue()==='uno\ndos','draft lost');assert(await p.evaluate(()=>window.__host.captureCalls.length)===0,'sent multiline');});
 await run('request shape, bounds, own context and no fetch',{},async p=>{await start(p);const q=await p.evaluate(()=>window.__host.captureCalls[0]);assert(q.cid===dataset.contexts[0].id,'not own');assert(q.body.own_context===q.cid,'own_context');assert(Object.keys(q.body).sort().join()==='contexts,default_context,examples,own_context,text,today','keys');assert(q.body.contexts.length<=2&&q.body.examples.length<=30,'limits');assert(q.body.contexts.every(c=>c.projects.length<=200&&c.topics.length<=400),'catalog limits');assert(q.body.today===await p.evaluate(()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}),'local date');fs.writeFileSync(path.join(evidence,'capture-request.json'),JSON.stringify(q,null,2));});
 await run('default context follows focused peer',{},async p=>{await p.locator('.ctx').last().locator('.band-add').click();await start(p);assert(await p.evaluate(()=>window.__host.captureCalls[0].body.default_context)===dataset.contexts[1].id,'default context');});
 await run('six line cap and checklist add/remove',{},async p=>{await p.locator('#capture-text').fill('a\nb\nc\nd\ne\nf\ng\nh');assert(await p.locator('#capture-text').evaluate(e=>e.getBoundingClientRect().height<=116),'height');await start(p);await p.locator('[data-capture-action="add"]').click();await p.locator('[data-capture-step="2"]').fill('Nuevo');await p.locator('[data-capture-remove="0"]').click();assert(await p.locator('[data-capture-step]').count()===2,'steps');assert(await p.locator('[data-capture-step="1"]').inputValue()==='Nuevo','step lost');});
 await run('fields in order, levels, warnings',{unknown:true},async p=>{await start(p);assert((await p.locator('[data-capture-field]').evaluateAll(es=>es.map(e=>e.dataset.captureField))).join()==='context,project_id,topic_id,title,description,checklist,due_date,horizon,starred','order');assert(await p.locator('[data-capture-field="project_id"]').textContent().then(t=>t.includes('Revisar')),'unknown not marked');assert(await p.locator('[data-capture-field="title"]').textContent().then(t=>t.includes('supuesto')),'likely');assert(!(await p.locator('[data-capture-field="context"]').textContent()).includes('supuesto'),'sure');assert((await p.locator('#capture-card').textContent()).includes('Sin modelo: solo reglas.')&&(await p.locator('#capture-card').textContent()).includes('Parece más de una tarea; se creará una sola.'),'warnings');});
 for(const peer of [false,true])await run('edit every field and confirm '+(peer?'peer':'own'),{},async p=>{await start(p);const c=dataset.contexts[peer?1:0];await p.locator('[data-capture="context"]').selectOption(c.id);if(peer)assert(await p.locator('[data-capture="project_id"]').inputValue()==='','project not cleared');await p.locator('[data-capture="project_id"]').selectOption(c.projects[0].id);await p.locator('[data-capture="topic_id"]').selectOption(c.topics[0]?.id||'');await p.locator('[data-capture="title"]').fill('Título editado');await p.locator('[data-capture="description"]').fill('Descripción editada');await p.locator('[data-capture-step="0"]').fill('Paso editado');await p.locator('[data-capture="due_date"]').fill('2026-12-24');await p.locator('[data-capture="horizon"]').selectOption('later');await p.locator('[data-capture-action="star"]').click();await p.locator('[data-capture-action="create"]').click();await p.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Tarea creada en'));const q=await p.evaluate(()=>window.__host.creates[0]);assert(q.cid===c.id,'wrong origin');assert(q.headers['Idempotency-Key']==='capture:c_'+ 'a'.repeat(32),'key');assert(JSON.stringify(q.body)===JSON.stringify({title:'Título editado',horizon:'later',project_id:c.projects[0].id,topic_id:c.topics[0]?.id||null,description:'Descripción editada',checklist:['Paso editado','Enviar'],due_date:'2026-12-24',starred:true}),'body');assert(await p.locator('#capture-text').inputValue()==='','not empty');assert(await p.locator('#capture-text').evaluate(e=>e===document.activeElement),'not focused');assert((await p.locator('#toast').textContent()).includes(c.label),'toast');assert(await p.evaluate(()=>window.__host.calls.filter(q=>q.method==='GET'&&q.path==='/api/v1/outline').length)>2,'no refresh');fs.writeFileSync(path.join(evidence,`create-${peer?'peer':'own'}.json`),JSON.stringify(q,null,2));});
 await run('double Enter only creates once',{createDelay:true},async p=>{await start(p);await p.locator('[data-capture="title"]').press('Enter');await p.keyboard.press('Enter');assert(await p.evaluate(()=>window.__host.creates.length)===1,'duplicate');await p.evaluate(()=>window.__host.finishCreate());});
 await run('description and step need modifier',{},async p=>{await start(p);await p.locator('[data-capture="description"]').press('Enter');assert(await p.evaluate(()=>window.__host.creates.length)===0,'description sent');await p.locator('[data-capture-step="0"]').press('Control+Enter');await p.waitForFunction(()=>window.__host.creates.length===1);});
 for(const action of ['button','Escape','Enter'])await run('cancel '+action,{},async p=>{await start(p);if(action==='button')await p.locator('[data-capture-action="cancel"]').click();else if(action==='Enter')await p.locator('[data-capture-action="cancel"]').press('Enter');else await p.locator('[data-capture="title"]').press('Escape');assert(await p.locator('#capture-card').count()===0,'card stays');assert(await p.locator('#capture-text').inputValue()==='Preparar informe','lost');assert(await p.evaluate(()=>window.__host.creates.length)===0,'created');});
 for(const options of [{network:true},{status:503},{status:422},{delay:true,timeout:true}])await run('capture failure '+JSON.stringify(options),options,async p=>{if(options.timeout)await p.clock.install();await p.locator('#capture-text').fill('Texto');await p.locator('#capture-text').press('Enter');if(options.timeout)await p.clock.fastForward(9100);await p.waitForFunction(()=>document.querySelector('#capture-error')?.textContent);assert(await p.locator('#capture-error').textContent()===(options.status===422?'Escribe la tarea.':'No se pudo analizar. Reintenta.'),'message');assert(await p.locator('#capture-text').inputValue()==='Texto','lost');});
 await run('create refused with a reason shows that reason',{createStatus:422,createDetail:'Ese proyecto se oculta en Próxima y Después. Elige otro proyecto.'},async p=>{await start(p);await p.locator('[data-capture-action="create"]').click();await p.waitForFunction(()=>document.querySelector('#capture-error')?.textContent);assert(await p.locator('#capture-error').textContent()==='Ese proyecto se oculta en Próxima y Después. Elige otro proyecto.','reason');assert(await p.locator('[data-capture="title"]').inputValue()==='Revisar informe','lost values');});
 await run('create refused without a reason keeps the plain message',{createStatus:422},async p=>{await start(p);await p.locator('[data-capture-action="create"]').click();await p.waitForFunction(()=>document.querySelector('#capture-error')?.textContent);assert(await p.locator('#capture-error').textContent()==='No se pudo crear. Reintenta.','message');});
 for(const options of [{createNetwork:true},{createStatus:503},{createStatus:409}])await run('create failure '+JSON.stringify(options),options,async p=>{await start(p);await p.locator('[data-capture-action="create"]').click();await p.waitForFunction(()=>document.querySelector('#capture-error')?.textContent);assert(await p.locator('#capture-error').textContent()===(options.createStatus===409?'Esa captura ya se usó.':'No se pudo crear. Reintenta.'),'message');assert(await p.locator('[data-capture="title"]').inputValue()==='Revisar informe','lost values');assert(await p.locator('[data-capture-action="cancel"]').count()===1,'no discard');});
 await run('refresh preserves draft/card, no storage, keyboard order',{},async p=>{await start(p);await p.locator('[data-capture="title"]').fill('Sin perder');await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForTimeout(80);assert(await p.locator('[data-capture="title"]').inputValue()==='Sin perder','refresh');assert(!(await p.evaluate(()=>JSON.stringify(localStorage))).includes('Sin perder'),'stored');await p.locator('[data-capture="context"]').focus();await p.keyboard.press('Tab');assert(await p.locator('[data-capture="project_id"]').evaluate(e=>e===document.activeElement),'tab order');await p.reload();await p.waitForSelector('#capture-text');assert(await p.locator('#capture-text').inputValue()===''&&await p.locator('#capture-card').count()===0,'reload retained');});
 for(const width of [390,560,1100])for(const scheme of ['light','dark'])await run(`screenshots ${width} ${scheme}`,{width,scheme},async p=>{fs.mkdirSync(path.join(evidence,'shots'),{recursive:true});if(width===560&&scheme==='light')await p.screenshot({path:path.join(evidence,'shots','empty.png'),fullPage:true});await start(p);assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow');await p.screenshot({path:path.join(evidence,'shots',`full-${width}-${scheme}.png`),fullPage:true});});
 await run('waiting screenshot',{delay:true},async p=>{await p.locator('#capture-text').fill('Preparar informe');await p.locator('#capture-text').press('Enter');assert(await p.locator('#capture-card').getAttribute('aria-busy')==='true','busy');await p.screenshot({path:path.join(evidence,'shots','waiting.png'),fullPage:true});await p.evaluate(()=>window.__host.finishCapture());});
 await run('unknown screenshot',{unknown:true},async p=>{await start(p);await p.screenshot({path:path.join(evidence,'shots','unknown.png'),fullPage:true});});
};
