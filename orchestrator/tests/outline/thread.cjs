/* Addenda 35–36: native-host transport, without network writes or real T3. */
'use strict';
const fs = require('fs');
const path = require('path');
const {installHost} = require('./fake-host.cjs');
module.exports = async ({browser, step, assert}) => {
  const web = path.resolve(__dirname, '../../dashboard/outline/web');
  const dataset = JSON.parse(fs.readFileSync(path.join(__dirname, 'data.json')));
  const open = async (options={}) => {
    const context = await browser.newContext({viewport:{width:options.width || 560,height:900},hasTouch:!!options.touch,isMobile:!!options.touch});
    const page = await context.newPage(); page.setDefaultTimeout(4000);
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    await context.route('**/*', route => {
      const u = new URL(route.request().url()), name = u.pathname === '/m' ? 'index.html' : u.pathname.slice(3);
      if (u.origin === 'http://127.0.0.1:38802' && ['index.html','outline.js','outline.css'].includes(name))
        return route.fulfill({path:path.join(web,name),contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
      return route.abort();
    });
    const setup = options => {
      const h=window.__host, original=window.OutlineHost.request;
      for(const c of h.states){c.thread_launch=options.capability!==false;c.can_write=options.writable!==false;
        for(const p of c.projects)p.repo_path=options.repo===false?null:'/synthetic/repo';}
      h.threadCalls=[];h.projectCalls=[];h.threadLinks=new Map();
      if(options.remember) {
        const c=h.states[0],task=c.horizons.week[0];
        localStorage.setItem('tareas.prefs.v1',JSON.stringify({threadProjects:{[JSON.stringify([c.id,task.project_id])]:options.remember}}));
      }
      window.OutlineHost.request=async(cid,q)=>{
        if(q.method==='GET'&&q.path.startsWith('/api/v1/outline/tasks/')){
          const id=decodeURIComponent(q.path.split('/').pop());
          return {status:200,json:{description:'Task description',links:h.threadLinks.get(cid+id)||[]}};
        }
        if(q.method==='GET'&&q.path.endsWith('/thread/projects')){
          h.projectCalls.push({cid,...q});
          if(options.listStatus)return {status:options.listStatus,json:{detail:'Lista no disponible.'}};
          return {status:200,json:{source:'file',default:null,projects:options.empty?[]:[
            {id:'alpha',title:'Alpha',path:'/synthetic/alpha'},
            {id:'zulu',title:'Zulu',path:'/synthetic/zulu'}]}};
        }
        if(q.method==='POST'&&q.path.endsWith('/thread')){
          h.threadCalls.push({cid,...q});
          if(options.delay)await new Promise(resolve=>{h.finishThread=resolve;});
          if(options.status)return {status:options.status,json:{detail:options.message||'Ruta no disponible.'}};
          const id=decodeURIComponent(q.path.split('/').at(-2));
          if(options.linked!==false)h.threadLinks.set(cid+id,[{thread_id:'fake-created'}]);
          return {status:201,json:{thread_id:'fake-created',environment_id:options.linked===false?null:'fake-env',linked:options.linked!==false,primary:true}};
        }
        return original(cid,q);
      };
    };
    await context.addInitScript(`(${installHost})(${JSON.stringify(dataset)}); (${setup})(${JSON.stringify(options)});`);
    await context.addInitScript(options => {
      window.__copied = []; window.__fetches = 0;
      window.fetch = () => { window.__fetches++; throw Error('unexpected fetch'); };
      Object.defineProperty(navigator, 'clipboard', {value:{writeText:async value => {
        if(options.copyFail) throw Error('clipboard denied'); window.__copied.push(value);
      }}});
      const h=window.__host, original=window.OutlineHost.request;
      for(const c of h.states)for(const rows of Object.values(c.horizons))for(const t of rows) {
        if(options.existing) {
          t.links={count:1,primary:'existing-thread',primary_url:options.url || null};
          h.threadLinks.set(c.id+t.id,[{thread_id:'existing-thread',url:options.url || null}]);
        }
      }
      window.OutlineHost.request=async(cid,q)=>{
        const r=await original(cid,q);
        if(q.method==='POST'&&q.path.endsWith('/thread')&&r.status===201&&options.url) r.json.url=options.url;
        return r;
      };
    }, options);
    await page.goto('http://127.0.0.1:38802/m');await page.waitForSelector('.row');
    const id=await page.locator('.row').first().getAttribute('data-id');
    const row=page.locator(`.row[data-id="${id}"]`);
    await row.focus();await page.keyboard.press('Enter');await page.waitForSelector('.thread-line');
    return {context,page,row,block:page.locator(`[data-block="${id}"]`),errors};
  };
  const run=(name,options,test)=>step('THREAD',name,async()=>{
    const o=await open(options);try{await test(o);assert(o.errors.length===0,'page errors');}finally{await o.context.close();}
  });
  const button=o=>o.block.locator('[data-act="thread-new"]');
  const ask=async o=>{await button(o).click();await o.block.locator('[data-act="thread-yes"]').waitFor();};
  const yes=async o=>{await ask(o);await o.block.locator('[data-act="thread-yes"]').click();};
  const url='https://app.t3.codes/threads/env/'+ 't'.repeat(150);
  for(const width of [390,560,1100]) for(const scheme of ['light','dark']) {
    await run('URL66 link wrapping '+width+' '+scheme,{width,existing:true,url},async o=>{
      await o.page.emulateMedia({colorScheme:scheme});
      const link=o.block.locator('.thread-line a');
      assert(await link.count()===1,'URL link absent');
      assert(await link.textContent()===url&&await link.getAttribute('href')===url,'URL not visible/href');
      assert(await link.getAttribute('target')==='_blank'&&await link.getAttribute('rel')==='noopener','link isolation');
      await o.block.getByRole('button',{name:'Copiar enlace',exact:true}).click();
      assert(await o.page.evaluate(()=>window.__copied[0])===url,'clipboard URL');
      assert(await o.page.evaluate(()=>window.__fetches)===0,'fetch called');
      assert(await o.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow');
      assert(await link.evaluate(el=>el.getBoundingClientRect().right<=innerWidth),'link clipped outside row');
      fs.mkdirSync(path.join(process.env.OUTLINE_EVIDENCE,'shots'),{recursive:true});
      await o.page.screenshot({path:path.join(process.env.OUTLINE_EVIDENCE,'shots',`thread-url-${width}-${scheme}.png`)});
    });
  }
  await run('URL66 fallback unchanged',{existing:true},async o=>{
    assert((await o.block.locator('.thread-line').textContent()).includes('Thread existing-thread'),'fallback label');
    await o.block.getByRole('button',{name:'Copiar id',exact:true}).click();
    assert(await o.page.evaluate(()=>window.__copied[0])==='existing-thread','fallback copy');
    fs.mkdirSync(path.join(process.env.OUTLINE_EVIDENCE,'shots'),{recursive:true});
    await o.page.screenshot({path:path.join(process.env.OUTLINE_EVIDENCE,'shots','thread-fallback.png')});
  });
  await run('URL66 create immediately shows URL',{url},async o=>{
    await yes(o);await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Thread creado'));
    assert(await o.block.locator('.thread-line a').textContent()===url,'new URL missing');
    assert(!(await o.page.locator('#toast').textContent()).includes('fake-created'),'toast ID');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===1,'create count');
    assert(await o.page.evaluate(()=>window.__fetches)===0,'fetch called');
  });
  await run('URL66 clipboard failure',{existing:true,url,copyFail:true},async o=>{
    await o.block.getByRole('button',{name:'Copiar enlace',exact:true}).click();
    await o.page.waitForFunction(()=>document.querySelector('#toast').textContent==='No se pudo copiar el enlace');
  });
  await run('control with write access and capability',{},async o=>{
    assert(await button(o).count()===1,'control absent');
  });
  for(const field of ['writable','capability'])await run('control absent without '+field,{[field]:false},async o=>{
    assert(await button(o).count()===0,'control rendered');
  });
  await run('inline confirmation and cancel never send',{},async o=>{
    await ask(o);assert((await o.block.locator('.thread-line').textContent()).includes('¿Crear thread?'),'question');
    await o.block.locator('[data-act="thread-no"]').click();
    assert(await button(o).count()===1,'cancel');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'cancel sent');
  });
  await run('pending cannot activate twice',{delay:true},async o=>{
    await yes(o);const b=button(o);assert(await b.textContent()==='Creando…'&&await b.isDisabled(),'pending');
    await b.evaluate(el=>el.click());assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===1,'duplicate');
    await o.page.evaluate(()=>window.__host.finishThread());
    await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Thread creado'));
  });
  for(const linked of [true,false])await run('success '+(linked?'linked':'unlinked'),{linked},async o=>{
    await yes(o);await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Thread creado'));
    const text=await o.page.locator('#toast').textContent();
    assert(text.includes('sin vincular')===!linked,'notice link status');
    assert(!text.includes('Deshacer'),'undo must be absent');
    assert(await o.block.locator('[data-copy-thread="fake-created"]').count()===1,'copy id absent');
    const calls=await o.page.evaluate(()=>window.__host.threadCalls);
    assert(calls.length===1&&calls[0].headers['X-Hermes-CSRF']==='1','transport contract');
  });
  for(const status of [409,403,404])await run('server refusal '+status,{status,message:'El servidor rechazó esta solicitud.'},async o=>{
    await yes(o);await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('El servidor rechazó'));
    assert(await o.block.locator('[data-copy-thread="fake-created"]').count()===0,'invented thread');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===1,'automatic retry');
    assert(await button(o).isEnabled(),'page left in error state');
  });
  await run('keyboard confirmation and >=24px targets',{width:390},async o=>{
    await button(o).focus();await o.page.keyboard.press('Enter');
    const no=o.block.locator('[data-act="thread-no"]'),yesButton=o.block.locator('[data-act="thread-yes"]');
    assert(await no.evaluate(el=>el===document.activeElement),'cancel focus');
    for(const b of [no,yesButton]){const box=await b.boundingBox();assert(box.width>=24&&box.height>=24,'small target');}
    await o.page.keyboard.press('Shift+Tab');await o.page.keyboard.press('Enter');
    await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Thread creado'));
    const box=await button(o).boundingBox();assert(box.width>=24&&box.height>=24,'launch target');
    assert(await o.page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'overflow');
  });
  await run('repository-less task opens project list with quiet paths',{repo:false},async o=>{
    await button(o).click();const pop=o.page.locator('[data-pop="thread"]');await pop.waitFor();
    assert(await pop.locator('[role="option"]').count()===2,'list');
    assert(await pop.locator('.pk-path').first().textContent()==='/synthetic/alpha','path');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'premature launch');
    assert(await o.page.evaluate(()=>window.__host.projectCalls.length)===1,'list transport');
    await o.page.screenshot({path:require('path').join(process.env.OUTLINE_EVIDENCE,'thread-picker-desktop.png')});
  });
  await run('project search matches title and path; keyboard choice confirms then cancels',{repo:false},async o=>{
    await button(o).click();const input=o.page.locator('.pk-in');await input.waitFor();
    await input.fill('/synthetic/zulu');
    assert(await o.page.locator('[role="option"]').count()===1,'search');
    await o.page.keyboard.press('Enter');
    assert((await o.block.locator('.thread-line').textContent()).includes('¿Crear thread en Zulu?'),'title confirmation');
    await o.block.locator('[data-act="thread-no"]').click();
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'cancel launched');
    assert(!await o.page.evaluate(()=>JSON.parse(localStorage.getItem('tareas.prefs.v1')||'{}').threadProjects),'cancel remembered');
  });
  await run('picker Escape cancels without a launch',{repo:false},async o=>{
    await button(o).click();await o.page.locator('.pk-in').waitFor();await o.page.keyboard.press('Escape');
    assert(await o.page.locator('[data-pop="thread"]').count()===0,'picker remains');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'escape launched');
  });
  await run('chosen id uses transport and successful choice is remembered first',{repo:false},async o=>{
    await button(o).click();await o.page.locator('.pk-in').waitFor();await o.page.keyboard.press('ArrowDown');
    await o.page.keyboard.press('Enter');await o.block.locator('[data-act="thread-yes"]').click();
    await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Thread creado'));
    const calls=await o.page.evaluate(()=>window.__host.threadCalls);
    assert(calls.length===1&&calls[0].body.project==='zulu','chosen id');
    await button(o).click();const first=o.page.locator('[role="option"]').first();await first.waitFor();
    assert((await first.textContent()).includes('Zulu')&&(await first.textContent()).includes('último'),'remembered order');
    const prefs=await o.page.evaluate(()=>JSON.parse(localStorage.getItem('tareas.prefs.v1')).threadProjects);
    assert(Object.values(prefs).includes('zulu'),'preferences missing');
  });
  await run('remembered preference survives page reload',{repo:false,remember:'zulu'},async o=>{
    await button(o).click();const first=o.page.locator('[role="option"]').first();await first.waitFor();
    assert((await first.textContent()).includes('Zulu'),'preference load');
  });
  await run('empty project list reports notice and no picker',{repo:false,empty:true},async o=>{
    await button(o).click();await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('T3 no tiene proyectos disponibles aquí.'));
    assert(await o.page.locator('[data-pop="thread"]').count()===0,'empty picker');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'empty launch');
  });
  for(const listStatus of [403,404])await run('list refusal '+listStatus,{repo:false,listStatus},async o=>{
    await button(o).click();await o.page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('Lista no disponible.'));
    assert(await button(o).isEnabled(),'error state');
    assert(await o.page.evaluate(()=>window.__host.projectCalls.length)===1,'list retried');
    assert(await o.page.evaluate(()=>window.__host.threadCalls.length)===0,'refusal launched');
  });
  await run('touch picker uses existing modal sheet and >=24px targets',{repo:false,width:390,touch:true},async o=>{
    await button(o).click();const pop=o.page.locator('[data-pop="thread"]');await pop.waitFor();
    assert(await pop.getAttribute('aria-modal')==='true','not modal');
    assert(await o.page.locator('#app').evaluate(el=>el.inert),'background not inert');
    for(const item of await pop.locator('[role="option"]').all()) {
      const box=await item.boundingBox();assert(box.width>=24&&box.height>=24,'small option');
    }
    assert(await o.page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'overflow');
    await o.page.screenshot({path:require('path').join(process.env.OUTLINE_EVIDENCE,'thread-picker-touch.png')});
    await o.page.keyboard.press('Escape');assert(!await o.page.locator('#app').evaluate(el=>el.inert),'inert remained');
  });

};
