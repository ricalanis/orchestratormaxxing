/* Strict, stateful two-dashboard API fake. Installed before production scripts. */
function installHost(dataset) {
  if (window.OutlineHost) return;
  const clone = x => JSON.parse(JSON.stringify(x));
  const H = ['today','week','next','later'];
  const states = clone(dataset.contexts);
  const calls = [], responses = new Map();
  let serial=0;
  for(const c of states) {
    // The prototype embeds only its first Later page. Complete its declared
    // synthetic volume for the API fake without inventing new groups.
    const originals=c.horizons.later.slice();
    while(c.horizons.later.length<(c.later_total||0) && originals.length) {
      const n=c.horizons.later.length;
      const source=originals[(n-originals.length)%originals.length];
      c.horizons.later.push({...clone(source),id:source.id+'-page-'+n,title:source.title+' · '+n});
    }
    c.can_write=true;c.version=1;c.focus={revision:0,timing:{}};
    for(const h of H) for(const t of c.horizons[h]) {
      t.revision=1;
      if(t.focused)c.focus.timing[t.id]={started_at:1700000000,accumulated_seconds:0};
    }
  }
  const find=(c,id)=>{for(const h of H){const i=c.horizons[h].findIndex(t=>t.id===id);if(i>=0)return {h,i,t:c.horizons[h][i]};}return null;};
  const snapshot=c=>({...clone(c),horizons:{...clone(c.horizons),later:[]},later:{count:c.horizons.later.length},peer:{}});
  const response=(status,json,headers={})=>({status,json:clone(json),headers});
  const api=window.__host={states,calls,failure:null,snapshot,find};
  window.OutlineHost={contexts:async()=>states.map(({id,label})=>({id,label})),request:async(cid,q)=>{
    const c=states.find(c=>c.id===cid);calls.push(clone({cid,...q}));
    const url=new URL(q.path,'http://127.0.0.1');const p=url.pathname,body=q.body||{},headers=q.headers||{};
    if(!c) return response(404,{});
    if(q.method==='GET'){
      if(p==='/api/v1/outline')return headers['If-None-Match']===String(c.version)?response(304,null):response(200,snapshot(c),{etag:String(c.version)});
      if(p==='/api/v1/outline/later'){const cursor=+url.searchParams.get('cursor'),limit=+url.searchParams.get('limit');const rows=c.horizons.later;return response(200,{rows:rows.slice(cursor,cursor+limit),cursor:cursor+limit<rows.length?cursor+limit:null,count:rows.length});}
      if(p.startsWith('/api/v1/topics/'))return response(200,c.topics.find(t=>t.id===decodeURIComponent(p.split('/').pop()))||{});
      const item=find(c,decodeURIComponent(p.split('/').pop()));return response(item?200:404,item?{description:item.t.body||'',links:[{thread_id:'synthetic-thread-id'}]}:{});
    }
    if(headers['X-Hermes-CSRF']!=='1'||!headers['Idempotency-Key'])return response(428,{});
    const key=cid+':'+headers['Idempotency-Key'];
    const signature=JSON.stringify([q.method,q.path,body]);
    if(responses.has(key)){const prior=responses.get(key);return prior.signature===signature?clone(prior.response):response(409,{});}
    if(api.failure && (!api.failure.cid||api.failure.cid===cid) && (!api.failure.field||Object.hasOwn(body,api.failure.field))){const failure=api.failure;api.failure=null;if(failure.network)throw Error('offline');if(failure.update)Object.assign(find(c,failure.id).t,failure.update);return response(failure.status||409,{});}
    if(!c.can_write)return response(401,{});
    let result;
    if(q.method==='POST'&&p==='/api/v1/topics'){const t={id:'topic-created-'+(++serial),name:body.name,revision:1};c.topics.push(t);result={topic_id:t.id,...t};}
    else if(p.startsWith('/api/v1/topics/')){const t=c.topics.find(t=>t.id===decodeURIComponent(p.split('/').pop()));if(!t)return response(404,{});if(Number(headers['If-Match'])!==(t.revision||0))return response(412,{});Object.assign(t,body,{revision:(t.revision||0)+1});result=t;}
    else if(q.method==='POST') {const t={id:'created-'+(++serial),title:body.title,status:'ready',revision:1,topic_id:body.topic_id||null,project_id:body.project_id||null,project:c.projects.find(p=>p.id===body.project_id)?.name||'',checklist:[],body:null,focused:false,starred:false};c.horizons[body.horizon].push(t);result={row:t};}
    else {
      const id=decodeURIComponent(p.split('/')[p.endsWith('/project')?3:p.split('/').length-1]);const L=find(c,id);if(!L)return response(404,{});
      if(Number(headers['If-Match'])!==L.t.revision)return response(412,{});
      if(p.startsWith('/api/v1/outline/tasks/')&&Object.keys(body).filter(x=>x!=='focus_revision').length!==1)return response(422,{});
      const t=L.t;
      if(body.focused!==undefined){if(body.focus_revision!==c.focus.revision)return response(409,{});c.focus.revision++;t.focused=body.focused;if(body.focused){for(const h of H)for(const other of c.horizons[h])if(other!==t)other.focused=false;c.focus.timing[t.id]={started_at:Date.now()/1000,accumulated_seconds:0};}}
      else if(body.horizon){c.horizons[L.h].splice(L.i,1);c.horizons[body.horizon].push(t);}
      else if(body.position!==undefined){c.horizons[L.h].splice(L.i,1);c.horizons[L.h].splice(body.position,0,t);}
      else if(body.checklist){const x=body.checklist,ck=t.checklist;if(x.op==='add'){if(!x.text.trim())return response(422,{});ck.splice(x.index??ck.length,0,{text:x.text,done:!!x.done});}else if(x.op==='remove')ck.splice(x.index,1);else if(x.op==='rename')ck[x.index].text=x.text;else ck[x.index].done=!ck[x.index].done;}
      else {Object.assign(t,body);if(body.description!==undefined)t.body=body.description;if(body.project_id)t.project=c.projects.find(p=>p.id===body.project_id)?.name||'';}
      t.revision++;result={row:clone(t),snapshot:{focus:clone(c.focus)}};
    }
    c.version++;const r=response(200,result);responses.set(key,{signature,response:clone(r)});return r;
  }};
  window.fetch=()=>{throw Error('fetch forbidden with OutlineHost');};
}
module.exports={installHost};
