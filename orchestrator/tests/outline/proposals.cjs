/* Addendum 30: approved prototype on production assets, real route shapes. */
'use strict';
const fs = require('fs');
const path = require('path');
const {installProposalHost} = require('./proposal-host.cjs');
module.exports = async ({browser, step, assert, fresh, file, renderedContrast}) => {
  const web = path.resolve(__dirname, '../../dashboard/outline/web');
  const row = id => `.row[data-id="${id.startsWith('q') ? 'personal' : 'work'}::${id}"]`;
  const pause = p => p.waitForTimeout(160);
  const refresh = async p => { await p.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await pause(p); };
  const state = (p, id) => p.evaluate(id => window.__host.proposals.find(x => x.id === id)?.state, id);
  const status = (p, id) => p.evaluate(id => {
    const h = window.__host; const c = h.states.find(c => c.id === (id.startsWith('q') ? 'personal' : 'work'));
    return h.find(c, id).t.status;
  }, id);
  const open = async (opts = {}) => {
    const ctx = await browser.newContext({viewport:{width:opts.width || 560,height:844}, colorScheme:opts.scheme || 'light'});
    const page = await ctx.newPage(); page.setDefaultTimeout(4000);
    const log = {blocked:0, errors:[]};
    page.on('pageerror', e => log.errors.push(e.message));
    page.on('console', m => {if(m.type() === 'error') log.errors.push(m.text());});
    await ctx.route('**/*', r => {
      const u = new URL(r.request().url()); const name = u.pathname === '/m' ? 'index.html' : u.pathname.slice(3);
      if (u.origin === 'http://127.0.0.1:38802' && ['index.html','outline.js','outline.css'].includes(name))
        return r.fulfill({path:path.join(web,name), contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
      log.blocked++; return r.abort();
    });
    await ctx.addInitScript(installProposalHost, opts);
    await page.goto('http://127.0.0.1:38802/m'); await page.waitForSelector('.pp'); await pause(page);
    return {ctx,page,log};
  };
  const block = async (p, id='w05') => {await p.focus(row(id)); await p.keyboard.press('Enter'); await p.waitForSelector('.actv'); await pause(p);};
  const queue = async p => {await p.click('.qb'); await p.waitForFunction(() => document.querySelectorAll('.is-queue .row').length === 7); await pause(p);};
  const answer = async (p,id,verb='apply') => {await p.click(`${row(id)} [data-act="prop-${verb}"]`); await pause(p);};
  const change = async (p, id='w04') => {await p.evaluate(id => window.__host.agent.propose('work',id,'blocked','Falta revisar.','codex@earth'), id);};
  const test = (q,name,fn) => step(q,name,async()=>{const o=await open();try{return await fn(o.page,o);}finally{await o.ctx.close();}});

  const toggle = '[data-act="act-toggle"]';
  const activityTest = (name, fn) => test('AC', name, async (p, o) => { await block(p); return fn(p, o); });
  await activityTest('default expanded, count and ARIA body', async p => {
    const b = p.locator(toggle);
    assert(await b.textContent() === 'Actividad · 6', 'timeline total');
    assert(await b.getAttribute('aria-expanded') === 'true', 'default expanded');
    const id = await b.getAttribute('aria-controls');
    assert(id && await p.locator(`[id="${id}"] .tl`).count() === 1, 'controlled body');
    assert(await p.locator('.tl .ev').count() === 4, 'initial timeline');
  });
  await activityTest('fold removes timeline, older link and composer; unfold restores', async p => {
    await p.click(toggle);
    assert(await p.locator('.tl,.ev-more,.cmt').count() === 0, 'body still rendered');
    const id = await p.locator(toggle).getAttribute('aria-controls');
    assert(await p.locator(`[id="${id}"]`).count() === 1, 'folded ARIA target missing');
    await p.click(toggle);
    assert(await p.locator('.tl .ev').count() === 4 && await p.locator('.ev-more,.cmt').count() === 2, 'body not restored');
    await p.click('.ev-more');
    assert(await p.locator('.tl .ev').count() === 6, 'older entries');
  });
  await activityTest('page preference spans tasks, contexts and reload', async p => {
    await p.click(toggle);
    await block(p, 'q01');
    assert(await p.locator(toggle).getAttribute('aria-expanded') === 'false', 'other dashboard');
    await p.reload(); await p.waitForSelector('.pp'); await block(p, 'w03');
    assert(await p.locator(toggle).getAttribute('aria-expanded') === 'false', 'reload');
    await p.click(toggle); await block(p, 'q01');
    assert(await p.locator(toggle).getAttribute('aria-expanded') === 'true', 'unfold not shared');
  });
  await activityTest('draft survives folding and task switching', async p => {
    await p.fill('.actv .cmt-in', 'Mi comentario sin enviar'); await p.click(toggle);
    assert(await p.locator(toggle).textContent() === 'Actividad · 6 · borrador', 'draft label');
    await block(p, 'q01'); assert(!/borrador/.test(await p.locator(toggle).textContent()), 'other task draft');
    await block(p); await p.click(toggle);
    assert(await p.inputValue('.actv .cmt-in') === 'Mi comentario sin enviar', 'lost draft');
    assert(!/borrador/.test(await p.locator(toggle).textContent()), 'expanded draft label');
  });
  for (const verb of ['apply', 'dismiss']) await activityTest('open proposal usable while folded: ' + verb, async p => {
    await p.click(toggle);
    const b = p.locator(`.blk .pps [data-act="prop-${verb}"]`);
    assert(await b.isVisible() && await b.isEnabled(), 'proposal hidden'); await b.click(); await pause(p);
    assert(await state(p, 'p_3') === (verb === 'apply' ? 'applied' : 'dismissed'), 'proposal action failed');
  });
  await activityTest('Tab reaches disclosure; Enter and Space toggle with focus retained', async p => {
    const b = p.locator(toggle); await b.focus(); await p.keyboard.press('Shift+Tab'); await p.keyboard.press('Tab');
    assert(await b.evaluate(e => e === document.activeElement), 'Tab order');
    for (const key of ['Enter', 'Space']) {
      const before = await b.getAttribute('aria-expanded'); await p.keyboard.press(key); await pause(p);
      assert(await b.getAttribute('aria-expanded') !== before, key + ' did not toggle');
      assert(await b.evaluate(e => e === document.activeElement), key + ' lost focus');
    }
  });
  await activityTest('folding works without session and issues no write', async p => {
    await p.evaluate(() => { window.__host.states[0].can_write = false; window.__host.states[0].version++; }); await refresh(p);
    const n = await p.evaluate(() => window.__host.calls.filter(c => c.method !== 'GET').length);
    assert(await p.locator(toggle).isEnabled(), 'read-only disclosure disabled'); await p.click(toggle);
    assert(await p.locator(toggle).getAttribute('aria-expanded') === 'false', 'read-only fold');
    assert(await p.evaluate(() => window.__host.calls.filter(c => c.method !== 'GET').length) === n, 'fold wrote');
  });
  await activityTest('empty timeline has no count', async p => {
    await block(p, 'w04'); assert(await p.locator(toggle).textContent() === 'Actividad', 'empty count');
  });
  for (const width of [390, 560, 1100]) for (const scheme of ['light', 'dark']) {
    await step('AC', `responsive ${width} ${scheme}`, async () => {
      const o = await open({width, scheme}); const p = o.page;
      try {
        await block(p);
        for (const folded of [false, true]) {
          if (folded) await p.click(toggle);
          assert(await p.locator(toggle).getAttribute('aria-expanded') === String(!folded), 'disclosure state');
          assert(await p.evaluate(() => document.documentElement.scrollWidth === innerWidth && document.body.scrollWidth <= innerWidth), 'horizontal overflow');
          if (width !== 560) await p.screenshot({path:path.join(process.env.OUTLINE_EVIDENCE, 'shots', `activity-${width}-${scheme}-${folded ? 'folded' : 'expanded'}.png`), fullPage:true});
        }
        assert(o.log.errors.length === 0 && o.log.blocked === 0, 'browser errors/blocked requests');
      } finally { await o.ctx.close(); }
    });
  }

  await step('Q1','sin propuestas: interfaz anterior y rutas ausentes',async()=>{
    const o=await fresh(browser,file);try{
      assert(await o.page.locator('.qb,.pp,.actv').count()===0,'new empty UI');
      await o.page.locator('.row').first().focus();await o.page.keyboard.press('Enter');await pause(o.page);
      assert(await o.page.locator('.actv').count()===0,'activity on absent routes');
    }finally{await o.ctx.close();}
  });
  await test('Q2','Propuestas suma contextos visibles y desaparece con cero',async p=>{
    assert(await p.locator('.qb .n').textContent()==='7','count');
    await p.click('.band-hide[data-ctx="personal"]');assert(await p.locator('.qb .n').textContent()==='5','hidden count');
    await p.evaluate(()=>{for(const x of window.__host.proposals)x.state='dismissed';for(const c of window.__host.states)c.version++;});
    await refresh(p);assert(await p.locator('.qb').count()===0,'zero count');
  });
  await test('Q3','línea de 24px con estado firma edad motivo y acciones',async p=>{
    const e=p.locator(`${row('w03')} .pp`);const text=await e.textContent();
    assert(/En revisión/.test(text)&&/claude@sun/.test(text)&&/min/.test(text)&&/Terminé/.test(text),'line content');
    assert((await e.boundingBox()).height===24,'line height');assert(await e.locator('button').count()===2,'actions');
  });
  await test('Q4','on_behalf_of y firma accesible sin GET de cola por refresco',async p=>{
    await p.setViewportSize({width:390,height:844});const e=p.locator(`${row('q01')} .pp`);
    assert((await e.getAttribute('aria-label')).includes('dot (codex@ubuntu)'),'accessible signer');
    assert(await e.locator('.pp-sg').isHidden(),'mobile signer');await refresh(p);
    assert(await p.locator(`${row('w03')} .pp-t`).evaluate(e=>e.scrollWidth<=e.clientWidth+1),'mobile age truncated');
    assert(await p.evaluate(()=>!window.__host.calls.some(c=>c.path.startsWith('/api/v1/proposals?'))),'extra GET');
  });
  await test('Q5','cinco propuestas a 390: primera fila antes de 240px',async p=>{
    await p.setViewportSize({width:390,height:844});assert(await p.locator('.row.has-pp').count()===5,'five proposals');
    const top=(await p.locator('.row').first().boundingBox()).y;assert(top<=240,'first row '+top);return {pass:true,detail:{firstRowTop:top}};
  });
  await test('Q6','Aplicar conserva orden posición altura y guarda estado',async p=>{
    const tops=()=>p.locator('.row').evaluateAll(es=>es.map(e=>[e.dataset.id,e.getBoundingClientRect().top]));
    const before=await tops();await answer(p,'w03');assert(JSON.stringify(before)===JSON.stringify(await tops()),'moved');
    assert(await status(p,'w03')==='review'&&await state(p,'p_1')==='applied','not stored');
    assert(/Aplicada: En revisión.*Deshacer/s.test(await p.locator(`${row('w03')} .pp`).textContent()),'settled');
    assert((await p.locator(`${row('w03')} .pp`).boundingBox()).height===24,'settled height');
  });
  await test('Q7','done/cancelled permanecen hasta cambiar vista y cuentan menos',async p=>{
    const n=Number(await p.locator('[data-h="week"] .n').textContent());
    await answer(p,'q01');await answer(p,'w07');assert(await p.locator(row('q01')).count()===1&&await p.locator(row('w07')).count()===1,'closed moved');
    assert(Number(await p.locator('[data-h="week"] .n').textContent())===n-2,'count');
    await p.click('[data-h="today"]');await p.click('[data-h="week"]');assert(await p.locator(row('q01')).count()===0,'closed retained after view');
  });
  await test('Q8','Deshacer aplica estado anterior y luego reopen',async p=>{
    await answer(p,'w03');const n=await p.evaluate(()=>window.__host.calls.length);
    await p.click(`${row('w03')} [data-act="prop-undo"]`);await pause(p);
    const calls=await p.evaluate(n=>window.__host.calls.slice(n).filter(c=>c.method!=='GET'),n);
    assert(calls.length===2&&calls[0].method==='PATCH'&&calls[0].body.status==='in_progress'&&calls[1].path.endsWith('/reopen'),'undo order');
    assert(await status(p,'w03')==='in_progress'&&await state(p,'p_1')==='open','undo state');
  });
  await test('Q9','Deshacer descartar y Ctrl+Z; nueva propuesta impide restaurar estado',async p=>{
    await answer(p,'w04','dismiss');await p.focus(row('w04'));await p.keyboard.press('Control+z');await pause(p);assert(await state(p,'p_2')==='open','dismiss undo');
    await answer(p,'w03');await change(p,'w03');await p.focus(row('w03'));await p.keyboard.press('Control+z');await pause(p);
    assert(await status(p,'w03')==='review','undo touched new proposal');assert(/otra|nueva/.test(await p.locator('#toast').textContent()),'missing refusal');
  });
  await test('Q10','A D Tab y foco siguiente en cola',async p=>{
    await p.focus(row('w03'));await p.keyboard.press('Tab');assert(await p.evaluate(()=>document.activeElement.dataset.act)==='prop-apply','Tab apply');
    await p.keyboard.press('Tab');assert(await p.evaluate(()=>document.activeElement.dataset.act)==='prop-dismiss','Tab dismiss');
    await p.focus(row('w03'));await p.keyboard.press('d');await pause(p);assert(await state(p,'p_1')==='dismissed','D');
    await p.keyboard.press('Control+z');await pause(p);await queue(p);await p.focus(row('w03'));await p.keyboard.press('a');await pause(p);
    assert(await p.evaluate(()=>document.activeElement.dataset.id)==='work::w04','queue next focus');
  });
  await test('Q11','cola con P: ambos contextos más nuevas primero incluye Después',async p=>{
    await p.focus(row('w03'));await p.keyboard.press('p');await p.waitForFunction(()=>document.querySelectorAll('.is-queue .row').length===7);
    const ids=await p.locator('.row').evaluateAll(es=>es.map(e=>e.dataset.id.split('::')[1]));
    assert(ids.join()==='w03,w04,w05,q01,w10,w07,q09','queue order '+ids);
    assert(await p.evaluate(()=>window.__host.calls.some(c=>c.path.startsWith('/api/v1/outline/later'))),'later not loaded');
    await p.keyboard.press('p');assert(await p.locator('.is-queue').count()===0,'P exit');
  });
  await test('Q12','llegada nueva espera Mostrar sin reordenar cola',async p=>{
    await queue(p);const ids=()=>p.locator('.row').evaluateAll(es=>es.map(e=>e.dataset.id).join());const before=await ids();
    await p.evaluate(()=>window.__host.agent.propose('work','w06','review','Listo.','grokbot'));await refresh(p);
    assert(await ids()===before,'queue changed');assert(/1 propuesta nueva/.test(await p.locator('.q-new').textContent()),'arrival');
    await p.click('[data-act="queue-new"]');assert(await p.locator('.row').first().getAttribute('data-id')==='work::w06','new first');
  });
  await test('Q13','reemplazo visible Cambió',async p=>{await change(p);await refresh(p);assert(/Cambió.*Bloqueada/s.test(await p.locator(`${row('w04')} .pp`).textContent()),'replacement');});
  await test('Q14','clic tardío 409 no aplica muestra nueva y aviso',async p=>{
    await change(p,'w03');await answer(p,'w03');assert(await status(p,'w03')==='in_progress','late applied');
    assert(/Cambió.*Bloqueada/s.test(await p.locator(`${row('w03')} .pp`).textContent()),'new line');
    assert(/cambió antes de responderla/.test(await p.locator('#toast').textContent()),'conflict notice');
  });
  await test('Q15','cambio fuera conserva línea y reduce contador',async p=>{
    await p.evaluate(()=>window.__host.agent.setStatus('personal','q01','blocked'));await refresh(p);
    assert(/Cerrada: la tarea cambió en otro lugar \(Bloqueada\)/.test(await p.locator(`${row('q01')} .pp`).textContent()),'external line');
    assert(await p.locator('.qb .n').textContent()==='6','external count');
  });
  await test('Q16','sin sesión: filas visibles sin escrituras y otro contexto operativo',async p=>{
    await p.evaluate(()=>{window.__host.states[0].can_write=false;window.__host.states[0].version++;});await refresh(p);
    assert(await p.locator(`${row('w03')} .pb-y`).isDisabled(),'enabled');const n=await p.evaluate(()=>window.__host.calls.filter(c=>c.method!=='GET').length);
    for(const k of ['a','d']){await p.focus(row('w03'));await p.keyboard.press(k);await pause(p);}
    assert(await p.evaluate(()=>window.__host.calls.filter(c=>c.method!=='GET').length)===n,'signed-out write');
    await answer(p,'q01');assert(await state(p,'p_6')==='applied','other context');await p.click('.qb');await pause(p);
    assert(/Trabajo.*Inicia sesión/.test(await p.locator('.is-queue .access-line').textContent()),'context notice');
  });
  await test('Q17','bloque completo origen thread acciones primero sin duplicar línea',async p=>{
    await block(p,'w03');const e=p.locator('.pps');assert(/claude@sun.*En revisión/s.test(await e.textContent()),'header');
    assert(/t3-code en sun/.test(await e.textContent()),'origin');assert(await e.locator('a').textContent()==='Abrir thread','thread');
    assert(await p.locator(`${row('w03')} .pp`).count()===0,'duplicate');
    assert((await p.locator('.blk button').first().getAttribute('data-act'))==='prop-apply','button order');
  });
  await test('Q18','Actividad ordenada propuestas previas y comentarios últimos cuatro',async p=>{
    await block(p);assert(await p.locator('.ev').count()===4,'last four');assert(await p.locator('[data-act="act-more"]').count()===1,'more');
    await p.click('[data-act="act-more"]');assert(await p.locator('.ev').count()===6,'full history');
    const text=await p.locator('.tl').textContent();assert(/aplicada por ti/.test(text)&&/descartada por ti/.test(text)&&/reemplazada por una más nueva/.test(text),'states');
    const want=await p.evaluate(()=>[...window.__host.proposals.filter(x=>x.task_id==='w05'&&x.state!=='open').map(x=>({at:x.created_at,body:x.reason})),...window.__host.comments.filter(x=>x.task_id==='w05').map(x=>({at:x.created_at,body:x.body}))].sort((a,b)=>a.at-b.at).map(x=>x.body));
    const bodies=await p.locator('.ev-b').allTextContents();assert(JSON.stringify(bodies)===JSON.stringify(want),'oldest first');
  });
  await test('Q19','agente firmado con regla 2px operador Tú sin regla',async p=>{
    await block(p);assert(/agente/.test(await p.locator('.ev.is-agent[data-ev="cmt"]').first().textContent()),'agent label');
    assert((await p.locator('.ev.is-agent').first().evaluate(e=>getComputedStyle(e).borderLeftWidth))==='2px','agent rule');
    assert(/^Tú/.test(await p.locator('.ev.is-me').textContent()),'operator label');
    assert((await p.locator('.ev.is-me').evaluate(e=>getComputedStyle(e).borderLeftWidth))==='0px','operator rule');
  });
  await test('Q20','comentario persiste refresco Ctrl+Enter botón y fallo restaura texto',async p=>{
    await block(p,'w03');await p.fill('.actv .cmt-in','Comentario de prueba');
    await p.evaluate(()=>window.__host.agent.comment('work','w03','Nuevo comentario del agente','codex@earth'));
    await refresh(p);assert(await p.inputValue('.actv .cmt-in')==='Comentario de prueba','draft');
    assert((await p.locator('.tl').textContent()).includes('Nuevo comentario del agente'),'new comment missing after refresh');
    await p.focus('.actv .cmt-in');await p.keyboard.press('Control+Enter');await pause(p);assert(await p.locator('.ev.is-me').count()===1,'sent');
    await p.fill('.actv .cmt-in','Texto preservado');await p.evaluate(()=>window.__host.failure={status:500});await p.click('[data-act="comment-send"]');await pause(p);
    assert(await p.inputValue('.actv .cmt-in')==='Texto preservado','failed draft');
  });
  await test('Q21','borrar confirma Sí No foco y DELETE real',async p=>{
    await block(p,'w03');await p.click('[data-act="comment-del"]');assert(/¿Borrar\? Sí No/.test(await p.locator('.ev-del').textContent()),'confirmation');
    await p.click('[data-act="comment-del-no"]');assert(await p.evaluate(()=>document.activeElement.dataset.act)==='comment-del','cancel focus');
    await p.click('[data-act="comment-del"]');await p.click('[data-act="comment-del-yes"]');await pause(p);
    assert(await p.locator('.ev[data-ev="cmt"]').count()===0,'deleted');
    assert(await p.evaluate(()=>window.__host.calls.some(c=>c.method==='DELETE'&&/^\/api\/comments\/[^/]+$/.test(c.path))),'wrong route');
  });
  await step('Q22','objetivos >=24x24 a 390 y 560 en todos estados',async()=>{
    let measured=0;for(const width of [390,560]){const o=await open({width});try{
      const check=async()=>{const sizes=await o.page.locator('.hd button,.pp button,.pps button,.pps a,.actv button,.actv textarea,.q-new button').evaluateAll(es=>es.filter(e=>e.getClientRects().length).map(e=>({w:e.getBoundingClientRect().width,h:e.getBoundingClientRect().height})));measured+=sizes.length;assert(sizes.every(r=>r.w>=24&&r.h>=24),'small target');};
      await check();await block(o.page);await check();await o.page.click('[data-act="comment-del"]');await check();await o.page.keyboard.press('Escape');await queue(o.page);await check();
    }finally{await o.ctx.close();}}return {pass:true,detail:{measured}};
  });
  await step('Q23','contraste real >=3:1 claro oscuro incluidos deshabilitados y cola',async()=>{
    const readings=[];for(const scheme of ['light','dark']){const o=await open({scheme});try{
      const measure=async()=>{for(const s of ['.qb','.pp-t','.pp-r','.pb','.pp-who','.pps-h','.pps-o','.pps-k','.ev-h','.ev-b','.ev-del','.actv .cmt-in','.proj','.q-new','.access-line']){
        if(await o.page.locator(s).first().isVisible()) readings.push({scheme,sel:s,...await renderedContrast(o.page,s)});
      }};await measure();await block(o.page);await measure();await o.page.keyboard.press('Escape');await change(o.page);await refresh(o.page);await measure();
      await o.page.evaluate(()=>{window.__host.states[0].can_write=false;window.__host.states[0].version++;});await refresh(o.page);await measure();await queue(o.page);await measure();
    }finally{await o.ctx.close();}}assert(readings.every(r=>r.ratio>=3),'low contrast '+JSON.stringify(readings.filter(r=>r.ratio<3)));return {pass:true,detail:{readings:readings.length,min:Math.min(...readings.map(r=>r.ratio))}};
  });
  await step('Q24','sin red errores ni overflow en seis tamaños/temas y estados',async()=>{
    let states=0;for(const width of [390,560,1100])for(const scheme of ['light','dark']){const o=await open({width,scheme});try{
      const check=async()=>{assert(await o.page.evaluate(()=>document.documentElement.scrollWidth===innerWidth),'overflow');states++;};
      await check();await o.page.screenshot({path:path.join(process.env.OUTLINE_EVIDENCE,`proposals-${width}-${scheme}.png`)});
      await block(o.page);await check();await o.page.keyboard.press('Escape');await queue(o.page);await check();await answer(o.page,'w03');await check();
      await change(o.page);await refresh(o.page);await check();assert(o.log.blocked===0&&!o.log.errors.length,'network/errors');
    }finally{await o.ctx.close();}}return {pass:true,detail:{states}};
  });
  await test('Q25','Después lleva el mismo resumen (también cubierto en backend)',async p=>{
    const r=await p.evaluate(()=>window.OutlineHost.request('personal',{method:'GET',path:'/api/v1/outline/later?cursor=0&limit=50'}));
    const x=r.json.rows.find(t=>t.id==='q09');assert(x.proposal.author==='codex@ubuntu'&&x.proposal.on_behalf_of==='dot','later summary');
  });
  await step('SEC','texto no ejecuta markup en motivo autor miembro origen comentario',async()=>{
    const text='<img src=x onerror="window.__injected=1">';const o=await open({text});try{
      await block(o.page,'w03');assert(await o.page.locator('.pps-r').textContent()===text,'reason text');
      assert((await o.page.locator('.pps-o').textContent()).includes(text),'origin text');
      assert((await o.page.locator('.ev-b').last().textContent())===text,'comment text');
      assert(await o.page.locator('img,[href^="javascript:"]').count()===0,'injected node/url');assert(await o.page.evaluate(()=>!window.__injected),'executed');
      assert(!o.log.errors.length&&!o.log.blocked,'injected request');
    }finally{await o.ctx.close();}
  });
  await step('HOST','host 403/404 oculta actividad conserva resumen sin fetch ni error',async()=>{
    for(const legacy of [403,404]){const o=await open({legacy});try{
      await o.page.focus(row('w03'));await o.page.keyboard.press('Enter');await pause(o.page);
      assert(await o.page.locator('.actv').count()===0,'unsupported activity');assert(await o.page.locator('.pps').count()===1,'summary lost');
      assert(!o.log.errors.length&&!o.log.blocked,'host error');assert(await o.page.locator('#toast').textContent()==='','error on screen');
    }finally{await o.ctx.close();}}
  });
};
