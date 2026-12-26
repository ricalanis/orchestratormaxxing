/* Deterministic capture API fixture. Never calls a model or network. */
function installCapture(options) {
  const h=window.__host, base=window.OutlineHost.request;
  h.captureCalls=[]; h.creates=[]; h.similarCalls=[];
  const prior=new Map();
  for(const c of h.states)c.can_write=options.writable!==false;
  window.OutlineHost.request=async(cid,q)=>{
    if(q.path==='/api/v1/outline/capture/similar') {
      h.similarCalls.push({cid,...q});
      if(options.similarDelay)await new Promise(resolve=>{h.finishSimilar=resolve;});
      if(options.similarFail)throw Error('offline');
      const c=h.states.find(c=>c.id===cid);
      const examples=Array.from({length:options.manyExamples?15:1},()=>({title:'Peer example',project_id:c.projects[0].id,topic_id:null}));
      return {status:200,json:{examples,projects:[{id:c.projects[0].id,description:'Peer description'}]}};
    }
    if(q.path==='/api/v1/outline/capture') {
      h.captureCalls.push({cid,...q});
      if(options.delay)await new Promise(resolve=>{h.finishCapture=resolve;});
      if(options.network)throw Error('offline');
      if(options.status)return {status:options.status,json:{detail:'Escribe la tarea.'}};
      const b=q.body;
      if(!h.states[0].can_write)return {status:401,json:{}};
      if(!b.text.trim()||b.text.trim().length>4000)return {status:422,json:{detail:!b.text.trim()?'Escribe la tarea.':'Texto demasiado largo.'}};
      const c=h.states[0], field=(value,level='sure')=>({value,level,by:level==='unknown'?'none':'rule'});
      return {status:200,json:{capture_id:'c_'+ 'a'.repeat(32),proposal:{context:field(c.id),project_id:field(options.unknown?null:c.projects[0].id,options.unknown?'unknown':'sure'),topic_id:field(null,'unknown'),title:field('Revisar informe','likely'),description:field('Detalle\n\nCaptura: '+b.text,'likely'),checklist:field(['Revisar','Enviar']),due_date:field('2026-12-20'),horizon:field('week'),starred:field(false)},warnings:options.unknown?['multiple_tasks','model_unavailable']:[],model:{used:!options.unknown,name:null,ms:0}}};
    }
    if(q.path==='/api/v1/outline/tasks'&&q.headers?.['Idempotency-Key']?.startsWith('capture:')) {
      h.creates.push({cid,...q});
      if(options.createDelay)await new Promise(resolve=>{h.finishCreate=resolve;});
      if(options.createNetwork)throw Error('offline');
      if(options.createStatus)return {status:options.createStatus,json:options.createDetail?{detail:options.createDetail}:{}};
      const key=cid+q.headers['Idempotency-Key'],signature=JSON.stringify(q.body);
      if(prior.has(key))return prior.get(key).signature===signature?prior.get(key).result:{status:409,json:{detail:'Esa captura ya se usó con otros datos.'}};
      const result=await base(cid,q);
      if(result.status<300){Object.assign(result.json.row,{body:q.body.description,checklist:q.body.checklist.map(text=>({text,done:false})),due_date:q.body.due_date,starred:q.body.starred});
        const c=h.states.find(c=>c.id===cid);Object.assign(h.find(c,result.json.row.id).t,result.json.row);result.json.version=c.version;result.json.snapshot=h.snapshot(c);prior.set(key,{signature,result});}
      return result;
    }
    return base(cid,q);
  };
}
module.exports={installCapture};
