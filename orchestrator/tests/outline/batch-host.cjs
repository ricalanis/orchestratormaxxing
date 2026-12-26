/* Batch API v1 fixture: all data and failures stay inside OutlineHost. */
function installBatches(options = {}) {
  const h = window.__host, base = window.OutlineHost.request;
  h.batchCalls = []; h.batchOptions = options;
  h.batches = h.states.map((c, n) => ({cid:c.id, id:'b_'+String(n+1).padStart(12,'0'), author:'codex@sun', origin:{on_behalf_of:'dot'}, title:n?'Pendientes personales':'Revisar entregas', note:'Confirmar antes de crear.', state:'open', created_at:1700000000+n,
    resolved_at:null,resolved_by:null,result:null,
    items:Array.from({length:7},(_,i)=>({index:i, task:{title:i===0&&options.long?'T'.repeat(300):'Tarea '+i,project_id:i===6?'missing':c.projects[0].id,topic_id:i===6?'missing':c.topics[0]?.id,description:'Detalle '+i,checklist:['Revisar','Enviar'],due_date:'2026-12-20',horizon:'next',starred:i===0},problems:i===6?['Elige un proyecto activo.']:[]}))}));
  for (const [i,c] of h.states.entries()) { c.can_write=options.writable!==false; if(!options.old || i===0)c.batches_open=options.zero?0:1; }
  window.OutlineHost.request=async(cid,q)=>{
    if(!q.path.startsWith('/api/v1/task-batches'))return base(cid,q);
    h.batchCalls.push({cid,...q});const o=h.batchOptions;
    if(o.delay)await new Promise(resolve=>{h.finishBatch=resolve;});
    if(o.network)throw Error('offline');
    const c=h.states.find(c=>c.id===cid);
    if(!c?.can_write)return {status:401,json:{}};
    if(q.method==='GET'){
      if(o.listFail)return {status:503,json:{}};
      const batches=h.batches.filter(b=>b.cid===cid&&b.state==='open').map(({cid,...b})=>b);
      return {status:200,json:{batches:batches.sort((a,b)=>b.created_at-a.created_at),count:batches.length}};
    }
    const [,id,verb]=q.path.match(/task-batches\/([^/]+)\/(apply|dismiss)$/)||[];
    const b=h.batches.find(b=>b.cid===cid&&b.id===id);
    if(!b)return {status:404,json:{}};
    if(o.status)return {status:o.status,json:{errors:o.status===422?[{index:2,detail:'El ciclo ya terminó.'}]:undefined}};
    if(b.state!=='open')return {status:409,json:{detail:'Ese lote ya se resolvió.'}};
    if(verb==='dismiss'){b.state='dismissed';c.batches_open--;c.version++;return {status:200,json:{batch:{id,state:b.state}}};}
    const indexes=q.body?.indexes??b.items.map(x=>x.index);
    const errors=indexes.flatMap(index=>{const item=b.items.find(x=>x.index===index);return item?item.problems.map(detail=>({index,detail})):[{index,detail:'Índice inválido.'}];});
    if(!indexes.length||errors.length)return {status:422,json:{detail:'Hay tareas inválidas en el lote.',errors}};
    const created=indexes.map(index=>{const t={...b.items[index].task,id:'created-batch-'+id+'-'+index,status:'ready',revision:1,body:b.items[index].task.description,checklist:b.items[index].task.checklist.map(text=>({text,done:false}))};c.horizons[t.horizon].push(t);return {index,id:t.id,title:t.title};});
    b.state='applied';b.result={created:created.map(({index,id})=>({index,id})),skipped:b.items.map(x=>x.index).filter(i=>!indexes.includes(i))};c.batches_open--;c.version++;
    return {status:201,json:{created,failed:null,version:String(c.version),snapshot:h.snapshot(c),batch:{id,state:b.state}}};
  };
}
module.exports={installBatches};
