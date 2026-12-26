module.exports=async function runRulings({browser,file,fresh,step,assert}) {
  const open=async(page,id)=>{await page.focus(`.row[data-id="${id}"]`);await page.keyboard.press('Enter');};
  const hostRows=page=>page.evaluate(()=>window.__host.states.map(c=>({id:c.id,focus:Object.values(c.horizons).flat().filter(t=>t.focused).map(t=>t.id)})));
  const ready=async page=>page.waitForFunction(()=>[...document.querySelectorAll('.band-add')].every(x=>!x.disabled));
  await step('B3','latest timer wins; setting focus clears other context; undo clears new then restores old',async()=>{
    const {ctx,page}=await fresh(browser,file);
    const ids=await page.evaluate(()=>{
      const hs=window.__host;const picks=hs.states.map(c=>{for(const t of Object.values(c.horizons).flat())t.focused=false;const t=c.horizons.week[0];t.focused=true;c.version++;c.focus.timing[t.id]={started_at:c.id==='work'?100:200,accumulated_seconds:1};return c.id+'::'+t.id;});
      document.dispatchEvent(new Event('visibilitychange'));return picks;
    });
    await page.waitForFunction(id=>document.querySelector('.fl-t')?.dataset.id===id,ids[1]);
    const target=await page.$$eval('.ctx[data-ctx="work"] .row',(rs,id)=>rs.find(r=>r.dataset.id!==id).dataset.id,ids[0]);
    await open(page,target);await page.click(`[data-block="${target}"] [data-act="focus"]`);
    await page.waitForFunction(()=>window.__host.states[1].horizons.week.every(t=>!t.focused));
    const rows=await hostRows(page);assert(rows[0].focus.length===1 && rows[1].focus.length===0,'cross context focus not exclusive');
    const writes=await page.evaluate(()=>window.__host.calls.filter(c=>c.body?.focused!==undefined));
    assert(writes[0].body.focused===true&&writes[0].cid==='work','new focus not written first');
    const n=writes.length;await page.focus(`.row[data-id="${target}"]`);await page.keyboard.press('Control+z');
    await page.waitForFunction(()=>window.__host.states[1].horizons.week.some(t=>t.focused));
    const undo=await page.evaluate(n=>window.__host.calls.filter(c=>c.body?.focused!==undefined).slice(n),n);
    assert(undo[0].body.focused===false,'undo did not clear new first');assert(undo.some(c=>c.cid==='personal'&&c.body.focused),'old context focus not restored');
    await ctx.close();return {pass:true,detail:{focusWrites:writes.length,undoWrites:undo.length}};
  });
  await step('B3','unwritable peer focus is left alone without warning; own focus wins',async()=>{
    const {ctx,page}=await fresh(browser,file);
    await page.evaluate(()=>{const c=window.__host.states[1];c.can_write=false;c.version++;const t=c.horizons.week[0];t.focused=true;c.focus.timing[t.id]={started_at:100,accumulated_seconds:0};document.dispatchEvent(new Event('visibilitychange'));});
    await page.waitForSelector('.ctx[data-ctx="personal"] .access-line');
    const id=await page.$eval('.ctx[data-ctx="work"] .row',r=>r.dataset.id);await open(page,id);await page.click(`[data-block="${id}"] [data-act="focus"]`);
    await page.waitForFunction(id=>document.querySelector('.fl-t')?.dataset.id===id,id);
    const calls=await page.evaluate(()=>window.__host.calls.filter(c=>c.cid==='personal'&&c.method!=='GET'));
    assert(!calls.length,'wrote signed out peer');assert(!(await page.textContent('#toast')).includes('sesión'),'extra warning');await ctx.close();
  });
  await step('B3','failed second focus write keeps successful first write and reports failure',async()=>{
    const {ctx,page}=await fresh(browser,file);
    await page.evaluate(()=>{const c=window.__host.states[1];const t=c.horizons.week[0];t.focused=true;c.version++;c.focus.timing[t.id]={started_at:100,accumulated_seconds:0};window.__host.failure={cid:'personal',field:'focused',status:401};document.dispatchEvent(new Event('visibilitychange'));});
    await ready(page);const id=await page.$eval('.ctx[data-ctx="work"] .row',r=>r.dataset.id);await open(page,id);await page.click(`[data-block="${id}"] [data-act="focus"]`);
    await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('sesión'));
    const rows=await hostRows(page);assert(rows[0].focus.length===1&&rows[1].focus.length===1,'partial success rolled back');await ctx.close();
  });
  await step('B4','topic controls follow each snapshot; no cross-context move',async()=>{
    const {ctx,page}=await fresh(browser,file);
    for(const cid of ['work','personal']){
      const id=await page.$eval(`.ctx[data-ctx="${cid}"] .row`,r=>r.dataset.id);await open(page,id);
      assert((await page.locator(`[data-block="${id}"] [data-act="pick-topic"]`).count())===(cid==='work'?1:0),'topic control wrong');
      await page.click(`[data-block="${id}"] [data-act="move"]`);
      assert((await page.locator('[data-sub="topic"]').count())===(cid==='work'?1:0),'topic move chip wrong');await page.keyboard.press('Escape');
    }
    await ctx.close();
  });
  await step('B5','thread ID is copyable; no thread navigation or creation',async()=>{
    const {ctx,page}=await fresh(browser,file);const id=await page.$eval('.row',r=>r.dataset.id);await open(page,id);
    await page.waitForSelector('[data-copy-thread]');
    await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.copied=value;}}}));
    await page.click('[data-copy-thread]');assert(await page.evaluate(()=>window.copied==='synthetic-thread-id'),'copy failed');
    assert(!(await page.locator('a[href*="thread"], [data-new-thread]').count()),'thread link or create');await ctx.close();
  });
  await step('B6','partial metadata failure keeps earlier save, later draft and same retry key',async()=>{
    const {ctx,page}=await fresh(browser,file);const id=await page.$eval('.row',r=>r.dataset.id);await open(page,id);
    await page.click(`[data-block="${id}"] [data-act="desc-edit"]`);await page.fill('.desc-in','Saved first field');
    await page.evaluate(()=>{window.__host.failure={field:'starred',network:true};});
    await page.click(`[data-block="${id}"] [data-act="star"]`);
    await page.waitForSelector('[data-retry-write]');
    const saved=await page.evaluate(id=>window.__host.find(window.__host.states[0],id.split('::')[1]).t,id);
    assert(saved.body==='Saved first field'&&!saved.starred,'partial save wrong');
    await page.click('#toast [data-retry-write]');
    await page.waitForFunction(id=>window.__host.find(window.__host.states[0],id.split('::')[1]).t.starred,id);
    const calls=await page.evaluate(()=>window.__host.calls.filter(c=>c.body?.starred!==undefined));
    assert(calls.length===2&&calls[0].headers['Idempotency-Key']===calls[1].headers['Idempotency-Key'],'retry key changed');
    const descriptions=await page.evaluate(()=>window.__host.calls.filter(c=>c.body?.description!==undefined).length);assert(descriptions===1,'earlier success replayed');await ctx.close();
  });
  await step('B7','task and topic creation offer no undo; topic rename reverses by renaming',async()=>{
    const {ctx,page}=await fresh(browser,file);await page.click('.ctx[data-ctx="work"] .gh-add');await page.fill('.new-in','Nondeletable task');await page.keyboard.press('Enter');
    assert(!(await page.locator('#toast [data-act="undo"]').count()),'task creation offers undo');await page.keyboard.press('Escape');
    const id=await page.$eval('.ctx[data-ctx="work"] .row',r=>r.dataset.id);await open(page,id);await page.click(`[data-block="${id}"] [data-act="pick-topic"]`);
    await page.fill('.pk-in','Topic created B7');await page.click('.pk li:has-text("Crear topic")');
    assert(!(await page.locator('#toast [data-act="undo"]').count()),'topic creation offers undo');
    await page.waitForFunction(()=>window.__host.states[0].topics.some(t=>t.name==='Topic created B7'));
    await page.click(`[data-block="${id}"] [data-act="pick-topic"]`);await page.click('.pk li:has-text("Renombrar")');await page.fill('.pk-in','Renamed B7');await page.keyboard.press('Enter');
    await page.waitForFunction(()=>window.__host.states[0].topics.some(t=>t.name==='Renamed B7'));
    await page.click('#toast [data-act="undo"]');await page.waitForFunction(()=>window.__host.states[0].topics.some(t=>t.name==='Topic created B7'));
    await ctx.close();
  });
  await step('B6','409 restores server title and preserves editable draft; network retry reuses key',async()=>{
    const {ctx,page}=await fresh(browser,file);const id=await page.$eval('.row',r=>r.dataset.id);
    await page.evaluate(id=>{window.__host.failure={field:'title',status:409,id:id.split('::')[1],update:{title:'Server conflict title'}};},id);
    await page.click(`.row[data-id="${id}"] .ttl-t`);await page.fill('.title-in','Conflict draft');await page.keyboard.press('Enter');
    await page.waitForSelector('.title-in');assert(await page.locator('.title-in').inputValue()==='Conflict draft','draft lost');
    await page.keyboard.press('Escape');assert(await page.locator(`.row[data-id="${id}"] .ttl-t`).textContent()==='Server conflict title','server state not restored');
    await page.evaluate(()=>{window.__host.failure={field:'title',network:true};});
    await page.click(`.row[data-id="${id}"] .ttl-t`);await page.fill('.title-in','Retry title');await page.keyboard.press('Enter');await page.waitForSelector('[data-retry-write]');
    await page.click('#toast [data-retry-write]');await page.waitForFunction(id=>window.__host.find(window.__host.states[0],id.split('::')[1]).t.title==='Retry title',id);
    const keys=await page.evaluate(()=>window.__host.calls.filter(x=>x.body?.title==='Retry title').map(x=>x.headers['Idempotency-Key']));assert(keys.length===2&&keys[0]===keys[1],'retry key changed');await ctx.close();
  });
  await step('B8','Later total includes closed rows before and after paging',async()=>{
    const {ctx,page}=await fresh(browser,file);
    const count=await page.evaluate(()=>window.__host.states.reduce((n,c)=>n+c.horizons.later.length,0));
    assert(Number(await page.locator('[data-h="later"] .n').textContent())===count,'initial total');
    await page.click('[data-h="later"]');await page.waitForSelector('.grp');
    assert(Number(await page.locator('[data-h="later"] .n').textContent())===count,'loaded total');await ctx.close();
  });

  await step('D12','Después offers no positional row drops or Alt-arrow reorder',async()=>{
    const {ctx,page}=await fresh(browser,file,{width:1100,height:3000});
    await page.click('[data-h="later"]');await page.waitForSelector('.grp');
    await page.fill('#q','a');
    const ids=await page.$$eval('.ctx[data-ctx="work"] .row',rs=>rs.map(r=>r.dataset.id));
    assert(ids.length>=2,'fixture needs two later rows');
    const before=await page.evaluate(()=>JSON.stringify(window.__host.states[0].horizons.later.map(t=>t.id)));
    await page.focus(`.row[data-id="${ids[0]}"]`);await page.keyboard.press('Alt+ArrowDown');
    await page.hover(`.row[data-id="${ids[0]}"] .tt`);
    const handle=await page.locator(`.row[data-id="${ids[0]}"] .mv`).boundingBox();
    const target=await page.locator(`.row[data-id="${ids[1]}"]`).boundingBox();
    await page.mouse.move(handle.x+handle.width/2,handle.y+handle.height/2);await page.mouse.down();
    await page.mouse.move(target.x+80,target.y+target.height/2,{steps:8});
    assert(await page.locator('.row.is-drop').count()===0,'positional target in Después');await page.mouse.up();
    const after=await page.evaluate(()=>JSON.stringify(window.__host.states[0].horizons.later.map(t=>t.id)));
    assert(before===after,'Después order changed');await ctx.close();
  });

};
