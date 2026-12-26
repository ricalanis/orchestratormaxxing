  /* OutlineHost protocol (optional, supplied before this script runs):
   * contexts(): Promise<Array<{id:string,label:string}>> in own-first order.
   * request(contextId,{method,path,headers,body}): Promise<{status,headers,json}>.
   * body/json are objects; headers is a plain object (response Headers also accepted).
   * The host owns authentication; with a host installed no fetch is ever called.
   */



(() => {
  'use strict';

  /* ---------- constants ---------- */
  const H = ['today', 'week', 'next', 'later'];
  const TASK_BUCKETS = [...H, 'unplaced'];
  const HL = { today: 'Hoy', week: 'Semana', next: 'Próxima', later: 'Después', unplaced: 'Sin fecha' };
  const EMPTY = {
    today: (c) => `Nada para hoy en ${c}.`,
    week: (c) => `Nada esta semana en ${c}.`,
    next: (c) => `Nada en Próxima para ${c}.`,
    later: (c) => `Nada en Después para ${c}.`,
  };
  const CLOSED = new Set(['done', 'rejected', 'cancelled', 'canceled', 'archived']);
  const QUIET = new Set(['backlog', 'todo', 'ready', 'done']);
  const SHOWN = { in_progress: 'En curso', running: 'En curso', blocked: 'Bloqueada', review: 'En revisión' };
  const LABEL = {
    backlog: 'Pendiente', todo: 'Por hacer', ready: 'Lista', in_progress: 'En curso',
    running: 'En ejecución', blocked: 'Bloqueada', review: 'En revisión', done: 'Terminada',
    rejected: 'Descartada', cancelled: 'Cancelada', canceled: 'Cancelada', archived: 'Archivada',
  };
  const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sept', 'oct', 'nov', 'dic'];
  const PREFS_KEY = 'tareas.prefs.v1';
  const svg = (body, cls = '') => `<svg class="i ${cls}" viewBox="0 0 16 16" aria-hidden="true">${body}</svg>`;
  const ICON = {
    chev: svg('<path d="M4 6l4 4 4-4"/>'),
    plus: svg('<path d="M8 3v10M3 8h10"/>'),
    star: svg('<path d="M8 1.8l1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.6l-3.8 2 .7-4.3-3.1-3 4.3-.6z"/>'),
    grip: svg('<circle cx="6" cy="4" r="1.1"/><circle cx="10" cy="4" r="1.1"/><circle cx="6" cy="8" r="1.1"/><circle cx="10" cy="8" r="1.1"/><circle cx="6" cy="12" r="1.1"/><circle cx="10" cy="12" r="1.1"/>', 'i-dots'),
    search: svg('<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5L14 14"/>'),
    x: svg('<path d="M4 4l8 8M12 4l-8 8"/>'),
    hide: svg('<path d="M2 8s2.2-4 6-4 6 4 6 4-2.2 4-6 4-6-4-6-4z"/><circle cx="8" cy="8" r="1.8"/><path d="M3 13L13 3"/>'),
    more: svg('<circle cx="3.5" cy="8" r="1.2"/><circle cx="8" cy="8" r="1.2"/><circle cx="12.5" cy="8" r="1.2"/>', 'i-dots'),
  };

  /* ---------- helpers ---------- */
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const norm = (s) => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const statusLabel = (s) => LABEL[s] || String(s || 'sin estado').replace(/_/g, ' ');
  const isClosed = (t) => CLOSED.has(t.status);
  const cmpArr = (a, b) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1; return 0; };
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
  const coarse = () => window.matchMedia('(pointer: coarse)').matches;
  const isText = (el) => !!el && (el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || (el.tagName === 'INPUT' && !['checkbox', 'radio', 'button'].includes(el.type)));

  function fmtDate(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
    if (!m) return { short: String(iso || ''), past: false };
    const d = new Date(+m[1], +m[2] - 1, +m[3]);
    const now = new Date(); now.setHours(0, 0, 0, 0);
    const short = `${+m[3]} ${MONTHS[+m[2] - 1]}` + (+m[1] !== now.getFullYear() ? ` ${m[1]}` : '');
    return { short, past: d < now, full: `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` };
  }
  /* How long ago, from epoch seconds: "2 h" on a row, "hace 2 h" in the block. Older than a week: the date. */
  function ago(sec, long = false) {
    const s = Math.max(0, Date.now() / 1000 - Number(sec || 0));
    const pre = long ? 'hace ' : '';
    if (s < 60) return 'ahora';
    if (s < 3600) return `${pre}${Math.floor(s / 60)} min`;
    if (s < 86400) return `${pre}${Math.floor(s / 3600)} h`;
    if (s < 7 * 86400) return `${pre}${Math.floor(s / 86400)} d`;
    const d = new Date(sec * 1000);
    return `${d.getDate()} ${MONTHS[d.getMonth()]}`;
  }

  /* ---------- proposals: agents propose a status, only the operator applies or dismisses ---------- */
  /* The member named first: "dot (codex@ubuntu)" when the author acts for someone, else the author.
   * The signer in brackets is hidden below 35rem (CSS) and always in the accessible name. */
  const whoText = (p) => ((p.on_behalf_of || p.origin?.on_behalf_of) ? `${p.on_behalf_of || p.origin?.on_behalf_of} (${p.author})` : String(p.author || 'agente'));
  const whoHtml = (p) => ((p.on_behalf_of || p.origin?.on_behalf_of)
    ? `<span class="pp-who">${esc(p.on_behalf_of || p.origin?.on_behalf_of)}<span class="pp-sg"> (${esc(p.author)})</span></span>`
    : `<span class="pp-who">${esc(p.author || 'agente')}</span>`);

  /* ---------- data ---------- */
  /* Each checklist item carries a client-only key (_k), so every action on an item finds it by identity,
   * not by a position that an earlier save may have shifted. The backend still gets the index at that time. */
  let ckSeq = 0;
  const newCk = () => 'k' + (ckSeq++);
  const uniqueIds = items => [...new Map(items.map(x=>[x.id,x])).values()];
  function topicName(c,t) {
    if(c.topics.filter(x=>norm(x.name.trim())===norm(t.name.trim())).length<2)return t.name;
    const tasks=uniqueIds(TASK_BUCKETS.flatMap(h=>c.horizons[h])).filter(x=>x.topic_id===t.id&&!isClosed(x));
    return `${t.name} · ${tasks.length} ${tasks.length===1?'tarea':'tareas'}`;
  }
  function prepare(d) {
    const out = clone(d && typeof d === 'object' ? d : { contexts: [] });
    out.status_values = Array.isArray(out.status_values) ? out.status_values : [];
    out.contexts = (Array.isArray(out.contexts) ? out.contexts : []).map((c) => {
      c.label = c.label || c.id;
      c.topics = uniqueIds(Array.isArray(c.topics) ? c.topics : []);
      c.projects = uniqueIds(Array.isArray(c.projects) ? c.projects : []);
      c.week_group_order = Array.isArray(c.week_group_order) ? c.week_group_order : [];
      c.horizons = c.horizons && typeof c.horizons === 'object' ? c.horizons : {};
      TASK_BUCKETS.forEach((h) => {
        c.horizons[h] = Array.isArray(c.horizons[h]) ? c.horizons[h] : [];
        c.horizons[h].forEach((t) => {
          t.checklist = Array.isArray(t.checklist) ? t.checklist : [];
          t.checklist.forEach((x) => { x._k = newCk(); });
        });
      });
      const total = Number(c.later_total);
      c.later_extra = Math.max(0, (Number.isFinite(total) ? total : 0) - c.horizons.later.length);
      return c;
    });
    return out;
  }
  const SOURCE = prepare({contexts: [], status_values: ["ready","backlog","in_progress","blocked","review","rejected","cancelled","done"]});
  let data = clone(SOURCE);
  let history = [];
  let seq = 0;

  const ctxById = (id) => data.contexts.find((c) => c.id === id);
  const allTasks = () => data.contexts.flatMap((c) => TASK_BUCKETS.flatMap((h) => c.horizons[h].map((t) => ({ c, h, t }))));
  function locate(id) {
    for (const c of data.contexts) for (const h of TASK_BUCKETS) {
      const i = c.horizons[h].findIndex((t) => t.id === id);
      if (i >= 0) return { c, h, i, t: c.horizons[h][i] };
    }
    return null;
  }
  /* Group keys: "T|<topic id>" or "P|<project id>" ("P|~<name>" when a task has no project id). */
  const gkey = (c, t) => (c.group_by === 'topic' && t.topic_id ? 'T|' + t.topic_id : 'P|' + (t.project_id != null ? t.project_id : '~' + (t.project || '')));
  const parseKey = (k) => ({ kind: k[0], raw: k.slice(2) });
  function gname(c, k) {
    const { kind, raw } = parseKey(k);
    if (kind === 'T') { const tp = c.topics.find((x) => x.id === raw); return tp ? tp.name : 'Topic sin nombre'; }
    if (raw.startsWith('~')) return raw.slice(1) || 'Sin proyecto';
    const p = c.projects.find((x) => x.id === raw);
    if (p) return p.name;
    const any = TASK_BUCKETS.flatMap((h) => c.horizons[h]).find((t) => t.project_id === raw && t.project);
    return any ? any.project : 'Sin proyecto';
  }
  function orderIdx(c, k) {
    const { kind, raw } = parseKey(k);
    const prefix = kind === 'T' ? 'topic:' : 'project:';
    const w = c.week_group_order.findIndex((e) => e === raw || e === prefix + raw);
    const li = (kind === 'T' ? c.topics : c.projects).findIndex((x) => x.id === raw);
    return [kind === 'T' ? 0 : 1, w < 0 ? 1e6 : w, li < 0 ? 1e6 : li];
  }
  function groupsFor(c, h, q) {
    const map = new Map();
    for (const t of c.horizons[h]) {
      const k = gkey(c, t);
      if (!map.has(k)) map.set(k, { key: k, name: gname(c, k), tasks: [] });
      map.get(k).tasks.push(t);
    }
    let gs = [...map.values()];
    if (q) {
      gs = gs.map((g) => (norm(g.name).includes(q) ? g : { ...g, tasks: g.tasks.filter((t) => norm(t.title).includes(q) || norm(t.project).includes(q)) }))
        .filter((g) => g.tasks.length);
    }
    // A row answered in this view stays where it was (no jump), even when the applied status closed it.
    const kept = (t) => !isClosed(t) || !!(ui.settled[t.id] && ui.settled[t.id].wasOpen);
    gs.forEach((g) => { g.open = g.tasks.filter(kept); g.closed = g.tasks.filter((t) => !kept(t)); g.n = g.open.filter((t) => !isClosed(t)).length; g.ord = orderIdx(c, g.key); });
    // Groups with open tasks first; groups holding only finished tasks go last. Después orders by open count.
    gs.sort((a, b) => (h === 'later' ? b.open.length - a.open.length : (a.open.length ? 0 : 1) - (b.open.length ? 0 : 1))
      || cmpArr(a.ord, b.ord) || a.name.localeCompare(b.name, 'es'));
    return gs;
  }
  /* The context's inbox: the first project whose name starts with "Inbox". */
  function inboxKey(c) {
    const p = c.projects.find((x) => norm(x.name).trim().startsWith('inbox'));
    return p ? 'P|' + p.id : null;
  }
  // Infer a topic's project from its tasks, then Inbox; otherwise require a choice.
  function topicProject(c, topicId) {
    const counts = new Map();
    TASK_BUCKETS.flatMap((h) => c.horizons[h]).filter((x) => x.topic_id === topicId && x.project_id != null)
      .forEach((x) => counts.set(x.project_id, (counts.get(x.project_id) || 0) + 1));
    const best = [...counts.entries()].sort((a, b) => b[1] - a[1])[0];
    if (best) return best[0];
    const ib = inboxKey(c);
    return ib ? parseKey(ib).raw : null;
  }
  function projectNote(c, key) {
    if (key[0] !== 'T') return '';
    const pid = topicProject(c, parseKey(key).raw);
    return pid == null ? '' : `<span class="nr-q" title="Proyecto de la nueva tarea">Proyecto: ${esc(gname(c, 'P|' + pid))}</span>`;
  }
  function datedGroupsFor(c, h, q) {
    return groupsFor(c,h,q).map(g => {
      if (!showStarred) return g;
      const keep = t => !t.starred || isClosed(t);
      return {...g,tasks:g.tasks.filter(keep),open:g.open.filter(keep),closed:g.closed.filter(keep),n:g.open.filter(t=>keep(t)&&!isClosed(t)).length};
    }).filter(g => g.tasks.length || ui.adding[addKey(c.id,g.key)]);
  }
  function openCount(c, h, q) {
    if (h === 'later' && !c.later_loaded) {
      if (q || !Number.isInteger(c.later_open_total)) return null;
      return c.later_open_total - (showStarred ? c.later_starred_total : 0);
    }
    return datedGroupsFor(c,h,q).reduce((n,g)=>n+g.n,0);
  }
  function defaultOpenStatus() {
    return ['todo', 'ready', 'backlog'].find((s) => data.status_values.includes(s))
      || data.status_values.find((s) => !CLOSED.has(s)) || 'todo';
  }

  /* ---------- composers ---------- */
  /* A composer's text is not a task until Enter: it is never created silently and never dropped. */
  const addKey = (ctx, key) => `${ctx}|${key}`;
  const hasText = (a) => !!(a && String(a.draft || '').trim());
  /* A group composer whose group is not on screen becomes its context's composer with that group chosen and
   * the text kept; an empty one closes. If that context composer already holds text of its own, the group
   * composer waits, unrendered, until its group is on screen again. */
  function parkAdding(k) {
    const ad = ui.adding[k];
    if (!ad) return;
    if (!hasText(ad)) { delete ui.adding[k]; return; }
    if (hasText(ui.ctxAdd[ad.ctx])) return;
    const c = ctxById(ad.ctx);
    const { kind, raw } = parseKey(ad.key);
    const topicOk = kind === 'T' && !!c && c.topics.some((tp) => tp.id === raw);
    ui.ctxAdd[ad.ctx] = { ctx: ad.ctx, topic: topicOk ? raw : null, project: kind === 'P' ? raw : null, draft: ad.draft };
    delete ui.adding[k];
  }

  /* ---------- preferences (client only, persisted) ---------- */
  const memStore = {};
  const store = {
    get(k) { try { return window.localStorage.getItem(k); } catch (e) { return Object.prototype.hasOwnProperty.call(memStore, k) ? memStore[k] : null; } },
    set(k, v) { memStore[k] = v; try { window.localStorage.setItem(k, v); } catch (e) { /* in-memory fallback */ } },
  };
  function loadPrefs() {
    let p = null;
    try { p = JSON.parse(store.get(PREFS_KEY) || 'null'); } catch (e) { p = null; }
    const ok = p && typeof p === 'object';
    let hidden = {};
    if (ok && p.hidden && typeof p.hidden === 'object') hidden = p.hidden;
    else if (ok && data.contexts.some((c) => c.id === p.view)) data.contexts.forEach((c) => { if (c.id !== p.view) hidden[c.id] = true; });
    return {
      hidden,
      activityCollapsed: ok && p.activityCollapsed === true,
      min: ok && p.min && typeof p.min === 'object' ? p.min : {},
      h: ok && H.includes(p.h) ? p.h : 'week',
      col: ok && p.col && typeof p.col === 'object' ? p.col : {},
      threadProjects: ok && p.threadProjects && typeof p.threadProjects === 'object' ? p.threadProjects : {},
    };
  }
  const prefs = loadPrefs();
  const savePrefs = () => store.set(PREFS_KEY, JSON.stringify(prefs));
  const visibleCtxs = () => data.contexts.filter((c) => !prefs.hidden[c.id]);
  /* Two columns: every context visible and open (the width is CSS's call, at 60rem). */
  const twoCols = () => data.contexts.length > 1 && data.contexts.every((c) => !prefs.hidden[c.id] && !prefs.min[c.id]);
  const colKey = (c, h, k) => `${c.id}|${h}|${k}`;
  /* Default: collapsed in Después, and everywhere for a group that holds only finished tasks. */
  function isCollapsed(c, h, k, doneOnly = false) {
    if (ui.search.trim()) return false;
    const v = prefs.col[colKey(c, h, k)];
    return v === undefined ? (h === 'later' || doneOnly) : !!v;
  }

  /* ---------- UI state (not persisted) ---------- */
  const ui = {
    open: null,          // { id, where: 'list' | 'focus' }
    editTitle: null,     // { id, draft }
    descEdit: null,      // task id
    descDraft: null,     // text of the open description field
    ckDraft: {},         // "<task id>:<item key>" -> typed text of a checklist item not yet saved
    ckNew: {},           // task id -> text typed in "Añadir paso"
    dueDraft: null,      // { id, v }: a date typed but not yet saved
    descFull: new Set(),
    doneOpen: new Set(),
    adding: {},          // group composers: "<ctx>|<group key>" -> { ctx, key, draft }
    ctxAdd: {},          // context composers: ctx id -> { ctx, topic, project, draft }
    search: '',
    searchOpen: false,
    pop: null,           // { kind, id?, ctx, anchor, q, idx, sheet, rename }
    activeRow: null,
    queue: false,        // "Propuestas": only tasks with an open proposal, both contexts, newest first
    queueOrder: null,    // task ids, frozen when the queue opens, so answering never reorders it
    settled: {},         // task id -> { verb, p, prevStatus, wasOpen }: answered or closed in this view
    changed: new Set(),  // task ids whose open proposal was replaced while on screen
    act: {},             // task id -> { comments, history, more } once loaded; { failed } when the routes are absent
    cmtDraft: {},        // task id -> comment typed and not sent (never sent by itself)
    delAsk: null,        // comment id waiting for "¿Borrar?"
  };

  /* Capture stays in memory across renders; cancellation invalidates late replies. */
  const capture = {text:'', card:null, busy:false, creating:false, error:'', generation:0, context:null};
  function captureView() {
    if (!data.contexts[0]?.can_write) return '';
    const p=capture.card?.proposal;
    const field=(key,label,control)=>`<div class="f" data-capture-field="${key}"><label class="flab" for="capture-${key}">${label}${p[key].level==='unknown'?' · Revisar':p[key].level==='likely'?' · supuesto':''}</label>${control}</div>`;
    const attr=key=>`id="capture-${key}" data-capture="${key}" data-fk="capture:${key}"`;
    const options=(items,value,empty=true)=>`${empty?'<option value="">Sin elegir</option>':''}${items.map(x=>`<option value="${esc(x.id)}"${x.id===value?' selected':''}>${esc(x.name||x.label)}</option>`).join('')}`;
    const actions=`<div class="acts">${p?`<button class="fbtn" type="button" data-capture-action="create" data-fk="capture:create"${capture.creating?' disabled':''}>${capture.creating?'Creando…':'Crear'}</button>`:''}<button class="lnk" type="button" data-capture-action="cancel" data-fk="capture:cancel">Descartar</button></div>`;
    let card='';
    if(capture.busy)card='<p class="hint" role="status">Pensando…</p>';
    else if(p) {
      const c=ctxById(p.context.value);
      const contexts=data.contexts.map(x=>({...x,label:data.contexts.filter(y=>y.label===x.label).length>1?`${x.label} · ${x.id}`:x.label}));
      card='<div class="capture-row">'+field('context','Contexto',`<select class="fv" ${attr('context')}>${options(contexts,p.context.value,false)}</select>`)
        +field('project_id','Proyecto',`<select class="fv" ${attr('project_id')}>${options(c?.projects||[],p.project_id.value)}</select>`)
        +field('topic_id','Topic',`<select class="fv" ${attr('topic_id')}>${options((c?.topics||[]).filter(t=>!p.project_id.value||!t.project_id||t.project_id===p.project_id.value).map(t=>({...t,name:topicName(c,t)})),p.topic_id.value)}</select>`)+'</div>'
        +field('title','Título',`<textarea class="title-in" rows="1" maxlength="200" ${attr('title')}>${esc(p.title.value)}</textarea>`)
        +field('description','Descripción',`<textarea class="desc-in" rows="3" maxlength="20000" ${attr('description')}>${esc(p.description.value)}</textarea>`)
        +(p.checklist.value.length?field('checklist','Pasos',`<ul class="checks" id="capture-checklist">${p.checklist.value.map((text,i)=>`<li class="ckr"><input class="ck-in" data-capture-step="${i}" data-fk="capture:step:${i}" aria-label="Paso ${i+1}" maxlength="500" value="${esc(text)}"><button type="button" class="lnk" data-capture-remove="${i}" aria-label="Quitar paso ${i+1}">Quitar</button></li>`).join('')}</ul><button class="lnk" type="button" data-capture-action="add">Añadir paso</button>`):'<div data-capture-field="checklist"><button class="lnk" type="button" data-capture-action="add">Añadir paso</button></div>')
        +'<div class="capture-row">'+field('due_date','Fecha',`<input class="fv" type="date" ${attr('due_date')} value="${esc(p.due_date.value||'')}">`)
        +field('horizon','Horizonte',`<select class="fv" ${attr('horizon')}>${options(H.map(id=>({id,name:HL[id]})),p.horizon.value,false)}</select>`)
        +`<span data-capture-field="starred">${p.starred.level==='sure'?'':`<span class="flab">${p.starred.level==='unknown'?'Revisar':'supuesto'}</span>`}<button type="button" class="fbtn" id="capture-starred" data-capture-action="star" data-fk="capture:starred" aria-pressed="${!!p.starred.value}">${p.starred.value?'Quitar estrella':'Estrella'}</button></span>`+actions+'</div>';
      card+=capture.card.warnings.map(w=>w==='multiple_tasks'?'<p class="hint">Parece más de una tarea; se creará una sola.</p>':w==='model_unavailable'?'<p class="hint">Sin modelo: solo reglas.</p>':'').join('');
    }
    return `<section class="capture"><label class="flab" for="capture-text">Captura</label><textarea id="capture-text" class="cmt-in" rows="1" maxlength="4000" data-fk="capture:text" placeholder="Captura: escribe la tarea como te venga">${esc(capture.text)}</textarea>${card?`<section id="capture-card" class="capture-card" role="region" aria-label="Propuesta de tarea" aria-busy="${capture.busy||capture.creating}">${card}${p?'':actions}</section>`:''}<p class="hint" id="capture-error" role="status">${esc(capture.error)}</p></section>`;
  }
  function growCapture(){const el=$('#capture-text');if(el){el.style.height='auto';el.style.height=Math.min(el.scrollHeight,116)+'px';}}
  function cancelCapture(){capture.generation++;capture.card=null;capture.busy=false;capture.error='';render();focusFk('capture:text');}
  async function captureBody(){
    const clean=v=>String(v||'').replace(/[\u0000-\u001f\u007f]/g,'').slice(0,200);
    const contexts=data.contexts.slice(0,2).map(c=>({id:c.id,label:clean(c.label),projects:c.projects.slice(0,200).map(p=>({id:p.id,name:clean(p.name)})),topics:c.topics.slice(0,400).map(t=>({id:t.id,name:clean(t.name),project_id:t.project_id||null}))}));
    // Round-robin projects and contexts after sorting each bucket by recency.
    const buckets=new Map();
    for(const c of data.contexts.slice(0,2))for(const t of TASK_BUCKETS.flatMap(h=>c.horizons[h])){const key=JSON.stringify([c.id,t.project_id]);if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push({c,t});}
    for(const rows of buckets.values())rows.sort((a,b)=>String(b.t.updated_at||b.t.created_at||'').localeCompare(String(a.t.updated_at||a.t.created_at||'')));
    const examples=[];
    while(examples.length<30&&[...buckets.values()].some(b=>b.length))for(const rows of buckets.values()){if(rows.length&&examples.length<30){const {c,t}=rows.shift();examples.push({context:c.id,title:clean(t.title),project_id:t.project_id||null,topic_id:t.topic_id||null});}}
    const d=new Date(),today=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
    const own=contexts[0].id,peer=contexts[1];
    let selected=[];
    if(peer){
      selected=examples.filter(e=>e.context===peer.id).slice(0,10);
      let timer;
      try{
        const r=await Promise.race([transport.request(peer.id,{method:'POST',path:'/api/v1/outline/capture/similar',body:{text:capture.text.trim(),limit:10},headers:{'X-Hermes-CSRF':'1'}}),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('timeout')),2000);})]);
        if(r.status===200&&Array.isArray(r.json?.examples)&&Array.isArray(r.json?.projects)){
          selected=r.json.examples.slice(0,10).map(e=>({...e,context:peer.id}));
          for(const p of peer.projects){const match=r.json.projects.find(q=>q.id===p.id);if(match)p.description=String(match.description||'').replace(/[\u0000-\u001f\u007f]/g,' ').slice(0,300);}
        }
      }catch(_){}finally{clearTimeout(timer);}
    }
    return {text:capture.text.trim(),today,own_context:own,default_context:contexts.some(c=>c.id===capture.context)?capture.context:contexts[0].id,contexts,examples:selected};
  }
  async function analyzeCapture(){
    if(capture.busy||capture.creating)return;
    capture.card=null;capture.busy=true;capture.error='';const generation=++capture.generation;render();
    let timer;
    try{
      const body=await captureBody();
      if(generation!==capture.generation)return;
      const r=await Promise.race([transport.request(data.contexts[0].id,{method:'POST',path:'/api/v1/outline/capture',body,headers:{'X-Hermes-CSRF':'1'}}),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('timeout')),9000);})]);
      if(generation!==capture.generation)return;
      if(r.status!==200)throw Object.assign(Error('capture'),{status:r.status,detail:r.json?.detail});
      capture.card=r.json;
    }catch(e){if(generation===capture.generation)capture.error=e.status===422?e.detail:'No se pudo analizar. Reintenta.';}
    finally{clearTimeout(timer);if(generation===capture.generation){capture.busy=false;render();if(capture.card)focusFk('capture:context');}}
  }
  async function createCapture(){
    if(!capture.card||capture.creating)return;
    const p=capture.card.proposal,cid=p.context.value;
    if(!writable(ctxById(cid))){capture.error='No se pudo crear. Reintenta.';render();return;}
    if(!p.title.value.trim()){capture.error='Escribe un título.';render();focusFk('capture:title');return;}
    if(!p.project_id.value&&!inboxKey(ctxById(cid))){capture.error='Elige un proyecto.';render();focusFk('capture:project_id');return;}
    const body={title:p.title.value.trim(),horizon:p.horizon.value,project_id:p.project_id.value||null,topic_id:p.topic_id.value||null,description:p.description.value,checklist:p.checklist.value.filter(t=>t.trim()),due_date:p.due_date.value||null,starred:!!p.starred.value};
    capture.creating=true;capture.error='';render();
    try{
      const r=await transport.request(cid,{method:'POST',path:'/api/v1/outline/tasks',body,headers:{'X-Hermes-CSRF':'1','Idempotency-Key':'capture:'+capture.card.capture_id}});
      if(r.status<200||r.status>=300)throw Object.assign(Error('create'),{status:r.status,detail:r.json?.detail});
      capture.card=null;capture.text='';toast('Tarea creada en '+ctxById(cid).label);await refreshContext(cid,true);
    }catch(e){capture.error=e.status===409?'Esa captura ya se usó.':e.status===422&&typeof e.detail==='string'&&e.detail?e.detail:'No se pudo crear. Reintenta.';}
    finally{capture.creating=false;render();if(!capture.card)focusFk('capture:text');}
  }
  document.addEventListener('focusin',e=>{const c=e.target.closest?.('[data-ctx]');if(c)capture.context=c.dataset.ctx;});
  document.addEventListener('input',e=>{
    const t=e.target;
    if(t.id==='capture-text'){capture.text=t.value;growCapture();}
    if(t.dataset.capture&&capture.card){capture.card.proposal[t.dataset.capture].value=t.value;capture.card.proposal[t.dataset.capture].level='sure';if(t.tagName==='TEXTAREA')autosize(t);}
    if(t.dataset.captureStep!==undefined&&capture.card)capture.card.proposal.checklist.value[+t.dataset.captureStep]=t.value;
  });
  document.addEventListener('change',e=>{
    const key=e.target.dataset.capture;if(!key||!capture.card)return;
    const p=capture.card.proposal;p[key].value=e.target.value||null;p[key].level='sure';
    if(key==='topic_id'&&p.topic_id.value&&!p.project_id.value){
      const c=ctxById(p.context.value),value=c.topics.find(t=>t.id===p.topic_id.value)?.project_id||topicProject(c,p.topic_id.value);
      if(c.projects.some(x=>x.id===value))p.project_id={value,level:'likely',by:'rule'};
      render();
    }
    if(key==='context'||key==='project_id'){
      const c=ctxById(p.context.value);
      if(!c.projects.some(x=>x.id===p.project_id.value))p.project_id={value:null,level:'unknown'};
      if(!c.topics.some(x=>x.id===p.topic_id.value&&(!x.project_id||x.project_id===p.project_id.value)))p.topic_id={value:null,level:'unknown'};
      render();
    }
  });
  document.addEventListener('click',e=>{
    const el=e.target.closest('[data-capture-action],[data-capture-remove]');if(!el)return;
    if(capture.creating)return;
    const action=el.dataset.captureAction;
    if(action==='cancel'){cancelCapture();return;}
    if(action==='create'){createCapture();return;}
    const p=capture.card?.proposal;if(!p)return;
    if(action==='star'){p.starred.value=!p.starred.value;p.starred.level='sure';}
    if(action==='add'&&p.checklist.value.length<50)p.checklist.value.push('');
    if(el.dataset.captureRemove!==undefined)p.checklist.value.splice(+el.dataset.captureRemove,1);
    render();if(action==='add')focusFk('capture:step:'+(p.checklist.value.length-1));
  });

  /* ---------- views ---------- */
  function viewHeader() {
    const q = norm(ui.search.trim());
    const tabs = H.map((h) => {
      const counts = visibleCtxs().map(c => openCount(c,h,q));
      const n = counts.includes(null) ? "…" : counts.reduce((sum,count)=>sum+count,0);
      const sel = prefs.h === h;
      return `<button type="button" role="tab" data-h="${h}" data-drop-h="${h}" aria-selected="${sel && !ui.queue}" tabindex="${sel ? 0 : -1}">${HL[h]}<span class="n">${n}</span></button>`;
    }).join('');
    // "Propuestas N": shown only while some visible context has an open proposal (or the queue is open).
    const pn = propCount();
    const qb = pn || ui.queue ? `<button type="button" class="qb" data-act="queue" data-fk="queue" aria-pressed="${ui.queue}" aria-label="Propuestas abiertas: ${pn}">Propuestas<span class="n">${pn}</span></button>` : '';
    return `${captureView()}<header class="hd${ui.searchOpen ? ' is-searching' : ''}${ui.queue ? ' is-queue' : ''}">
      <div class="hd1">
        <h1 class="ttl">Tareas</h1>
        ${qb}${batchContexts().length && (batchCount() || batches.open) ? `<button type="button" class="qb" data-act="batches" data-fk="batches" aria-pressed="${batches.open}">Lotes <span class="n">${batchCount()}</span></button>` : ''}<button type="button" class="ib" data-act="menu" aria-label="Más acciones" aria-haspopup="menu">${ICON.more}</button>
      </div>
      <div class="hd2">
        <div class="tabs" role="tablist" aria-label="Horizonte">${tabs}</div>
        <div class="srch"><input type="search" id="q" data-fk="search" placeholder="Buscar…" aria-label="Buscar tareas y grupos" autocomplete="off" value="${esc(ui.search)}"><button type="button" class="ib srch-close" data-act="search-close" aria-label="Cerrar búsqueda">${ICON.x}</button></div>
        <button type="button" class="ib srch-open" data-act="search-open" aria-label="Buscar">${ICON.search}</button>
      </div>
    </header>`;
  }

  function viewFocus() {
    const f = focusedTask();
    if (!f) return '';
    const open = ui.open && ui.open.where === 'focus' && ui.open.id === f.t.id;
    return `<div class="fl" data-focus-line>
        <span class="fl-k">Foco</span><span data-focus-timer></span><span class="fl-c">${esc(f.c.label)} · ${HL[f.h]}</span>
        <button type="button" class="fl-t" data-act="focus-open" data-id="${esc(f.t.id)}" aria-expanded="${open}">${esc(f.t.title)}</button>
        <button type="button" class="lnk" data-act="focus-clear" data-id="${esc(f.t.id)}">Quitar</button>
      </div>${open ? `<div class="fl-blk">${viewBlock(f.c, f.t)}</div>` : ''}`;
  }

  function viewList() {
    if (batches.open) return batchView();
    const q = norm(ui.search.trim());
    const hidden = data.contexts.filter((c) => prefs.hidden[c.id]).map((c) => `<p class="hidn" data-hidden="${esc(c.id)}"><span>${esc(c.label)} oculto</span><span aria-hidden="true"> · </span><button type="button" class="lnk" data-act="show" data-ctx="${esc(c.id)}" data-fk="show:${esc(c.id)}" aria-label="Mostrar ${esc(c.label)}">Mostrar</button></p>`).join('');
    if (ui.queue) return viewQueue(hidden);
    return `<main class="list" aria-label="Tareas de ${HL[prefs.h]}">${showStarred ? viewStarred(q) : ''}${visibleCtxs().map((c) => viewCtx(c, prefs.h, q)).join('')}${hidden}</main>`;
  }

  function viewStarred(q) {
    const contexts = visibleCtxs();
    const tasks = allTasks().filter(({c,t}) => contexts.includes(c) && t.starred && !isClosed(t)
      && (!q || norm([t.title,t.project,c.label,gname(c,gkey(c,t))].join(' ')).includes(q)));
    const notices = contexts.filter(c => !c.starred_available).map(c =>
      `<p class="empty">${records.get(c.id)?.loaded ? `Actualiza el tablero de ${esc(c.label)} para ver sus tareas con estrella.` : `Cargando estrellas de ${esc(c.label)}…`}</p>`).join('');
    const rows = contexts.map(c => {
      const own = tasks.filter(item => item.c === c);
      if (!own.length) return '';
      return `<div class="starred-context" data-ctx="${esc(c.id)}"><ul class="rows">${own.map(({h,t}) => viewRow(c,h,{key:gkey(c,t)},t,false,`${c.label} · ${HL[h]}`,true)).join('')}</ul>${accessLine(c)}</div>`;
    }).join('');
    const empty = !tasks.length && !notices ? `<p class="empty">${q ? 'Ninguna tarea con estrella coincide.' : 'Marca una tarea con estrella para verla aquí.'}</p>` : '';
    return `<section class="starred-section" aria-label="Con estrella"><h2 class="starred-heading">Con estrella <span class="n">${tasks.length}</span></h2>${notices}${rows}${empty}</section>`;
  }

  function viewCtx(c, h, q) {
    const gs = datedGroupsFor(c,h,q);
    const n = gs.reduce((s, g) => s + g.n, 0);
    const min = !!prefs.min[c.id];
    let body = '';
    if (!min) {
      const composing = !!ui.ctxAdd[c.id];
      if (composing) body += viewCtxComposer(c);
      if (h === 'later' && !c.later_loaded && !records.get(c.id)?.error) {
        body += '<p class="empty" aria-busy="true">Cargando tareas…</p>';
      } else if (!gs.length) {
        body += q
          ? `<p class="empty">Nada coincide con «${esc(ui.search.trim())}» en ${esc(c.label)}.</p>`
          : `<p class="empty">${esc(EMPTY[h](c.label))}${composing ? '' : ` <button type="button" class="lnk" data-act="ctx-add" data-ctx="${esc(c.id)}" aria-label="Añadir tarea en ${esc(c.label)}">+ Tarea</button>`}</p>`;
      } else {
        body += gs.map((g) => viewGroup(c, h, g)).join('');
      }
      if (h === 'later' && c.later_extra > 0 && !q) {
        body += `<p class="more">${c.later_extra} ${c.later_extra === 1 ? 'tarea más' : 'tareas más'} en Después, fuera de esta página.</p>`;
      }
    }
    return `<section class="ctx" data-od-id="contexto-${esc(c.id)}" data-ctx="${esc(c.id)}" aria-label="${esc(c.label)}">
      <div class="bandw"><button type="button" class="band" data-act="band" data-ctx="${esc(c.id)}" data-fk="band:${esc(c.id)}" aria-expanded="${!min}"><span>${esc(c.label)}</span><span class="n">${n}</span>${ICON.chev}</button><div class="band-ctl"><button type="button" class="band-add" data-act="ctx-add" data-ctx="${esc(c.id)}" aria-label="Añadir tarea en ${esc(c.label)}">${ICON.plus}<span class="ba-l">Tarea</span></button><button type="button" class="band-hide" data-act="hide" data-ctx="${esc(c.id)}" aria-label="Ocultar ${esc(c.label)}">${ICON.hide}<span class="ba-l">Ocultar</span></button></div></div>${accessLine(c)}${body}</section>`;
  }

  /* Context composer: a title and the task's place. In Trabajo two chips, Topic (optional) and Proyecto;
   * in Personal one, Proyecto. A project chosen by hand wins; otherwise the topic's project, else the inbox. */
  function ctxPlace(c, a) {
    const topicId = c.group_by === 'topic' ? a.topic : null;
    const ib = inboxKey(c);
    const projectId = a.project != null ? a.project : (topicId ? topicProject(c, topicId) : (ib ? parseKey(ib).raw : null));
    return { topicId, projectId, auto: a.project == null };
  }
  function viewCtxComposer(c) {
    const a = ui.ctxAdd[c.id];
    const cid = esc(c.id);
    const { topicId, projectId, auto } = ctxPlace(c, a);
    const chip = (pick, inner, label, cls = '') => `<button type="button" class="chip${cls}" data-act="cc-pick" data-pick="${pick}" data-ctx="${cid}" data-fk="ccchip:${pick}" aria-haspopup="dialog" aria-label="${esc(label)}">${inner}${ICON.chev}</button>`;
    let chips = '';
    if (!topicId && projectId == null) {
      // No inbox and nothing chosen yet: one required choice (a topic or a project at work).
      const work = c.group_by === 'topic';
      const txt = work ? 'Elige un grupo' : 'Elige un proyecto';
      chips = chip(work ? 'group' : 'project', `<span>${txt}</span>`, `${txt}, obligatorio`, ' is-req');
    } else {
      if (c.group_by === 'topic') {
        const tn = topicId ? gname(c, 'T|' + topicId) : '';
        chips += chip('topic', topicId ? `<small class="chip-k">Topic:</small><span>${esc(tn)}</span>` : '<small class="chip-k">Topic</small>', topicId ? `Topic: ${tn}. Cambiar` : 'Topic: ninguno. Elegir');
      }
      if (projectId == null) {
        // A topic with no project of its own and no inbox: the project is required.
        chips += chip('project', '<span>Elige un proyecto</span>', 'Proyecto: obligatorio. Elegir', ' is-req');
      } else {
        const pn = gname(c, 'P|' + projectId);
        chips += chip('project', `<small class="chip-k">Proyecto:</small><span>${esc(pn)}</span>`, `Proyecto: ${pn}${auto ? ', automático' : ''}. Cambiar`, auto ? ' is-auto' : '');
      }
    }
    return `<div class="cc" data-ctx="${cid}"><input class="cc-in" data-fk="ccnew:${cid}" data-ctx="${cid}" placeholder="Nueva tarea" aria-label="Nueva tarea en ${esc(c.label)}" autocomplete="off" value="${esc(a.draft)}">${chips}</div>`;
  }

  function viewGroup(c, h, g) {
    const doneOnly = !g.open.length;
    const col = isCollapsed(c, h, g.key, doneOnly);
    const projects = new Set(g.tasks.map((t) => t.project_id ?? t.project));
    const mixed = g.key[0] === 'T' && projects.size > 1;
    const dk = colKey(c, h, g.key);
    const doneOpen = ui.doneOpen.has(dk);
    const ak = addKey(c.id, g.key);
    const adding = ui.adding[ak];
    const attrs = `data-ctx="${esc(c.id)}" data-key="${esc(g.key)}"`;
    let inner = '';
    if (!col) {
      if (adding) inner += `<div class="newrow" data-add="${esc(ak)}"><input class="new-in" data-fk="new:${esc(ak)}" ${attrs} placeholder="Nueva tarea en ${esc(g.name)}" aria-label="Nueva tarea en ${esc(g.name)}" autocomplete="off" value="${esc(adding.draft || '')}">${projectNote(c, g.key)}</div>`;
      inner += `<ul class="rows">${g.open.map((t) => viewRow(c, h, g, t, mixed)).join('')}</ul>`;
      if (doneOnly) {
        inner += `<ul class="rows rows-done">${g.closed.map((t) => viewRow(c, h, g, t, mixed)).join('')}</ul>`;
      } else if (g.closed.length) {
        // A finished task can still hold a proposal (to reopen it): the line says so, nothing else moves.
        const pc = g.closed.filter((t) => t.proposal).length;
        inner += `<button type="button" class="donel" data-act="done-list" data-dk="${esc(dk)}" aria-expanded="${doneOpen}">${g.closed.length} ${g.closed.length === 1 ? 'terminada' : 'terminadas'}${pc ? ` · ${pc} con propuesta` : ''}</button>`;
        if (doneOpen) inner += `<ul class="rows rows-done">${g.closed.map((t) => viewRow(c, h, g, t, mixed)).join('')}</ul>`;
      }
    }
    return `<div class="grp${g.open.length ? '' : ' is-quiet'}" data-group="${esc(g.key)}" data-ctx="${esc(c.id)}">
      <div class="gh" data-drop-group="${esc(g.key)}" data-ctx="${esc(c.id)}">
        <button type="button" class="gh-t" data-act="group" ${attrs} aria-expanded="${!col}">${ICON.chev}<span class="gh-n">${esc(g.name)}</span>${c.group_by === 'topic' && g.key[0] === 'P' ? '<span class="gh-q">sin topic</span>' : ''}<span class="n">${doneOnly ? `${g.closed.length} ${g.closed.length === 1 ? 'terminada' : 'terminadas'}` : g.n}</span>${col && g.tasks.some((t) => t.proposal) ? `<span class="gh-q">· ${g.tasks.filter((t) => t.proposal).length} con propuesta</span>` : ''}</button>
        <button type="button" class="gh-add" data-act="add" ${attrs} aria-label="Añadir tarea en ${esc(g.name)}">${ICON.plus}</button>
      </div>${inner}</div>`;
  }

  function viewRow(c, h, g, t, mixed, where = '', pinned = false) {
    const id = esc(t.id);
    const closed = isClosed(t);
    const open = !!ui.open && ui.open.where === 'list' && ui.open.id === t.id;
    const editing = !!ui.editTitle && ui.editTitle.id === t.id;
    const meta = [];
    if (SHOWN[t.status]) meta.push(`<span class="st st-${esc(t.status)}">${SHOWN[t.status]}</span>`);
    else if (!QUIET.has(t.status)) meta.push(`<span class="st">${esc(statusLabel(t.status))}</span>`);
    if (t.due_date) { const d = fmtDate(t.due_date); meta.push(`<span class="due${d.past && !closed ? ' is-past' : ''}" title="${esc(d.full || '')}">${esc(d.short)}</span>`); }
    if (t.checklist.length) meta.push(`<span class="ckc" aria-label="Checklist">${t.checklist.filter((x) => x.done).length}/${t.checklist.length}</span>`);
    if (t.focused) meta.push('<span class="fo">Foco</span>');
    meta.push(`<button type="button" class="star${t.starred ? ' is-on' : ''}" data-act="star" data-id="${id}" aria-pressed="${!!t.starred}" aria-label="Estrella" tabindex="-1">${ICON.star}</button>`);
    meta.push(`<button type="button" class="dt" data-act="detail" data-id="${id}" aria-expanded="${open}" aria-label="${open ? 'Ocultar detalles' : 'Ver detalles'}" tabindex="-1">${ICON.chev}</button>`);
    const proj = where && !pinned ? ` <span class="proj">${esc(where)}</span>` : mixed ? ` <span class="proj">${esc(t.project || gname(c, 'P|' + t.project_id))}</span>` : '';
    const title = editing
      ? `<textarea class="title-in" data-fk="title:${id}" data-id="${id}" rows="1" aria-label="Título">${esc(ui.editTitle.draft)}</textarea>`
      : `<div class="tt-c"><span class="ttl-t" data-act="edit-title" data-id="${id}">${esc(t.title)}</span>${proj}</div>`;
    // The proposal line sits under the title; the open block shows the same proposal in full instead.
    const pl = open ? '' : propLine(c, t);
    return `<li class="row${closed ? ' is-done' : ''}${open ? ' is-open' : ''}${pl ? ' has-pp' : ''}" data-id="${id}" data-fk="row:${id}" data-ctx="${esc(c.id)}" data-h="${h}" data-key="${esc(g.key)}" tabindex="-1" aria-expanded="${open}">
      <button type="button" class="mv" data-act="move" ${pinned ? '' : `data-drag="${id}"`} aria-label="Mover" aria-haspopup="dialog" tabindex="-1">${ICON.grip}</button>
      <label class="cb"><input type="checkbox" data-act="done" data-id="${id}" data-fk="done:${id}" ${closed ? 'checked' : ''} aria-label="Terminada" tabindex="-1"></label>
      <div class="tt">${title}${pinned ? `<div class="starred-location">${esc(where)}</div>` : ''}</div>
      <div class="meta">${meta.join('')}</div>${pl}
    </li>${open ? `<li class="blk-li">${viewBlock(c, t)}</li>` : ''}`;
  }

  /* One quiet line: → status · who · age · reason (cut), then Aplicar and Descartar. After an answer the
   * same line, same height, says what happened and offers Deshacer, so answering never moves the list. */
  function propLine(c, t) {
    const id = esc(t.id);
    const s = ui.settled[t.id];
    const p = propOf(t);
    if (p) {
      const ch = ui.changed.has(t.id) ? '<span class="pp-ch">Cambió</span> · ' : '';
      return `<div class="pp" data-pp="${id}" role="group" aria-label="Propuesta de ${esc(whoText(p))}: ${esc(statusLabel(p.status))}. ${esc(p.reason || '')}">
        <span class="pp-t" title="${esc(whoText(p))}: ${esc(p.reason || '')}">${ch}<span class="pp-k" aria-hidden="true">→ </span><b class="pp-s">${esc(statusLabel(p.status))}</b> · ${whoHtml(p)} · <span class="pp-a">${esc(ago(p.created_at))}</span></span><span class="pp-r" title="${esc(p.reason || '')}"> · ${esc(p.reason || '')}</span>
        <button type="button" class="pb pb-y" data-act="prop-apply" data-id="${id}" data-fk="pa:${id}" aria-label="Aplicar: pasar a ${esc(statusLabel(p.status))}">Aplicar</button><button type="button" class="pb" data-act="prop-dismiss" data-id="${id}" data-fk="pd:${id}" aria-label="Descartar la propuesta">Descartar</button>
      </div>`;
    }
    if (!s) return '';
    return `<div class="pp is-settled" data-pp="${id}" role="group" aria-label="Propuesta respondida"><span class="pp-t">${esc(settledText(s))}</span>${s.verb === 'applied' || s.verb === 'dismissed' ? `<button type="button" class="pb" data-act="prop-undo" data-id="${id}" data-fk="pu:${id}">Deshacer</button>` : ''}</div>`;
  }
  function settledText(s) {
    const st = statusLabel(s.p.status);
    if (s.verb === 'applied') return `Aplicada: ${st} · ${whoText(s.p)}`;
    if (s.verb === 'dismissed') return `Descartada: ${st} · ${whoText(s.p)}`;
    if (s.verb === 'elsewhere-applied') return `Aplicada en otro lugar: ${st}`;
    if (s.verb === 'conflict') return 'La propuesta ya no estaba abierta. No se cambió nada.';
    return `Cerrada: la tarea cambió en otro lugar (${statusLabel(s.status)})`;
  }

  /* The open proposal in full, at the top of the open block. */
  function propSection(c, t) {
    const p = propOf(t);
    const s = ui.settled[t.id];
    const id = esc(t.id);
    if (!p) return s ? `<div class="pps is-settled">${propLine(c, t)}</div>` : '';
    const o = p.origin || {};
    const from = [o.harness, o.machine].filter(Boolean).join(' en ');
    const safeUrl = o.url && /^(https?:\/\/|\/(?!\/)|#)/i.test(o.url);
    const thread = safeUrl ? `<a class="lnk" href="${esc(o.url)}">Abrir thread</a>` : (o.thread_id ? `<span>Thread ${esc(o.thread_id)}</span>` : '');
    const origin = from || thread ? `<div class="pps-o">${from ? `Desde ${esc(from)}` : ''}${from && thread ? ' · ' : ''}${thread}</div>` : '';
    return `<section class="pps" aria-label="Propuesta">
      <div class="pps-h">${ui.changed.has(t.id) ? '<span class="pp-ch">Cambió</span> · ' : ''}${whoHtml(p)} propone <b>${esc(statusLabel(p.status))}</b> · ${esc(ago(p.created_at, true))}</div>
      <p class="pps-r">${esc(p.reason || '')}</p>${origin}
      <div class="pps-a"><button type="button" class="fbtn" data-act="prop-apply" data-id="${id}" aria-label="Aplicar: pasar a ${esc(statusLabel(p.status))}">Aplicar</button><button type="button" class="fbtn" data-act="prop-dismiss" data-id="${id}">Descartar</button><span class="pps-k"><kbd>A</kbd> aplica · <kbd>D</kbd> descarta</span></div>
    </section>`;
  }

  /* Activity: earlier proposals and comments in one timeline, oldest first, then the comment box.
   * Rendered only once the routes answered, so a dashboard without them looks exactly as before. */
  const STATE_WORD = { applied: 'aplicada', dismissed: 'descartada', superseded: 'reemplazada por una más nueva' };
  function activitySection(c, t) {
    const a = ui.act[t.id];
    if (!a || a.failed || !a.loaded) return '';
    const id = esc(t.id);
    const items = [
      ...a.history.map((p) => ({ at: p.created_at, kind: 'prop', p })),
      ...a.comments.map((m) => ({ at: m.created_at, kind: 'cmt', m })),
    ].sort((x, y) => x.at - y.at);
    const folded = prefs.activityCollapsed;
    const bodyId = `activity-body:${id}`;
    const label = `Actividad${items.length ? ' · ' + items.length : ''}${folded && ui.cmtDraft[t.id] ? ' · borrador' : ''}`;
    const heading = `<button type="button" class="lnk" data-act="act-toggle" data-id="${id}" data-fk="activity:${id}" aria-expanded="${!folded}" aria-controls="${bodyId}">${label}</button>`;
    if (folded) return `<section class="actv" aria-label="Actividad">${heading}<div id="${bodyId}" hidden></div></section>`;
    const LIMIT = 4;
    const hiddenN = a.more ? 0 : Math.max(0, items.length - LIMIT);
    const shown = items.slice(hiddenN);
    const li = shown.map((x) => {
      if (x.kind === 'prop') {
        const p = x.p;
        const by = p.resolved_by && p.state !== 'superseded' ? (p.resolved_by === 'operator' ? ' por ti' : ` por ${p.resolved_by}`) : '';
        return `<li class="ev is-agent" data-ev="prop"><div class="ev-h">${whoHtml(p)} propuso <b>${esc(statusLabel(p.status))}</b> · ${esc(STATE_WORD[p.state] || p.state)}${esc(by)} · <span>${esc(ago(p.created_at, true))}</span></div><p class="ev-b">${esc(p.reason || '')}</p></li>`;
      }
      const m = x.m;
      const mine = m.author_kind === 'operator';
      const ask = ui.delAsk === String(m.id);
      const del = ask
        ? `<span class="ev-del">¿Borrar? <button type="button" class="lnk" data-act="comment-del-yes" data-id="${id}" data-cid="${esc(m.id)}" data-fk="cdy:${esc(m.id)}">Sí</button> <button type="button" class="lnk" data-act="comment-del-no" data-id="${id}" data-fk="cdn:${esc(m.id)}">No</button></span>`
        : `<button type="button" class="lnk ev-del" data-act="comment-del" data-id="${id}" data-cid="${esc(m.id)}" data-fk="cd:${esc(m.id)}" aria-label="Borrar comentario de ${esc(mine ? 'ti' : m.author)}">Borrar</button>`;
      return `<li class="ev${mine ? ' is-me' : ' is-agent'}" data-ev="cmt" data-cid="${esc(m.id)}"><div class="ev-h"><b>${esc(mine ? 'Tú' : m.author)}</b>${mine ? '' : ' · agente'} · <span>${esc(m.pending ? 'enviando…' : ago(m.created_at, true))}</span> ${m.pending ? '' : del}</div><p class="ev-b">${esc(m.body)}</p></li>`;
    }).join('');
    const more = hiddenN ? `<button type="button" class="lnk ev-more" data-act="act-more" data-id="${id}">Ver ${hiddenN} ${hiddenN === 1 ? 'anterior' : 'anteriores'}</button>` : '';
    return `<section class="actv" aria-label="Actividad">
      ${heading}<div id="${bodyId}">${more}${li ? `<ol class="tl">${li}</ol>` : ''}
      <div class="cmt"><textarea class="cmt-in" data-fk="cmt:${id}" data-id="${id}" rows="1" placeholder="Escribe un comentario" aria-label="Comentario">${esc(ui.cmtDraft[t.id] || '')}</textarea><button type="button" class="fbtn" data-act="comment-send" data-id="${id}">Comentar</button></div>
    </div></section>`;
  }

  /* The queue: every task of a visible context with an open proposal, newest first, in one flat list.
   * Its order is frozen while it is open; proposals that arrive meanwhile wait behind one line. */
  function queueTasks() {
    return visibleCtxs().flatMap((c) => TASK_BUCKETS.flatMap((h) => c.horizons[h].map((t) => ({ c, h, t }))))
      .filter((x) => x.t.proposal || ui.settled[x.t.id]);
  }
  function viewQueue(hiddenLines) {
    const all = queueTasks();
    const byNew = (a, b) => (propOf(b.t)?.created_at || 0) - (propOf(a.t)?.created_at || 0);
    // The order freezes once Después has loaded where it is needed, so a late page never counts as "new".
    const loading = visibleCtxs().some((c) => records.get(c.id)?.loadingLater);
    const order = ui.queueOrder || all.filter((x) => x.t.proposal).sort(byNew).map((x) => x.t.id);
    if (!loading) ui.queueOrder = order;
    const fresh = all.filter((x) => x.t.proposal && !order.includes(x.t.id));
    const rows = order.map((id) => all.find((x) => x.t.id === id)).filter(Boolean);
    const list = rows.map(({ c, h, t }) => `<div class="q-it" data-ctx="${esc(c.id)}"><ul class="rows">${viewRow(c, h, { key: gkey(c, t) }, t, false, `${c.label} · ${HL[h]} · ${gname(c, gkey(c, t))}`)}</ul></div>`).join('');
    const open = rows.filter((x) => x.t.proposal).length;
    const nw = fresh.length ? `<p class="q-new">${fresh.length} ${fresh.length === 1 ? 'propuesta nueva' : 'propuestas nuevas'}<span aria-hidden="true"> · </span><button type="button" class="lnk" data-act="queue-new">Mostrar</button></p>` : '';
    const empty = !open ? `<p class="empty">${rows.length ? 'No quedan propuestas abiertas.' : 'No hay propuestas abiertas.'}</p>` : '';
    // Signed out somewhere: say where, once, at the top; that context's actions are disabled below.
    const access = visibleCtxs().filter((c) => !writable(c) && rows.some((x) => x.c === c)).map((c) => `<div class="access-line">${esc(c.label)} · ${accessLine(c).replace(/^<div class="access-line">|<\/div>$/g, '')}</div>`).join('');
    return `<main class="list is-queue" aria-label="Propuestas abiertas, más nuevas primero">${access}${nw}${empty}${list}${hiddenLines}</main>`;
  }

  function viewBlock(c, t) {
    const id = esc(t.id);
    let desc;
    if (ui.descEdit === t.id) {
      desc = `<textarea class="desc-in" data-fk="desc:${id}" data-id="${id}" rows="6" aria-label="Descripción">${esc(ui.descDraft ?? (t.body || ''))}</textarea><div class="hint">Ctrl+Enter guarda · Esc cancela</div>`;
    } else if (t.body) {
      const full = ui.descFull.has(t.id);
      desc = `<div class="desc${full ? '' : ' clamp'}" data-act="desc-edit" data-id="${id}" data-fk="descv:${id}" tabindex="0" role="button" aria-label="Editar descripción">${esc(t.body)}</div><button type="button" class="lnk desc-more" data-act="desc-more" data-id="${id}">${full ? 'ver menos' : 'ver más'}</button>`;
    } else {
      desc = `<button type="button" class="lnk" data-act="desc-edit" data-id="${id}" data-fk="descv:${id}">Añadir descripción</button>`;
    }
    const pending = failedDrafts.get(t.id);
    if (pending) t={...t,...pending};
    const checks = t.checklist.map((x, i) => { const k = esc(x._k); return `<li class="ckr"><label class="ckb"><input type="checkbox" data-act="ck-toggle" data-id="${id}" data-i="${i}" data-k="${k}" data-fk="ckt:${id}:${k}" ${x.done ? 'checked' : ''} aria-label="Paso hecho"></label><input class="ck-in${x.done ? ' is-done' : ''}" data-ck="${i}" data-k="${k}" data-id="${id}" data-fk="ck:${id}:${k}" value="${esc(ui.ckDraft[`${t.id}:${x._k}`] ?? x.text)}" aria-label="Paso ${i + 1}" autocomplete="off"></li>`; }).join('');
    const due = ui.dueDraft && ui.dueDraft.id === t.id ? ui.dueDraft.v : t.due_date;
    const statuses = [...new Set([...data.status_values, t.status].filter(Boolean))];
    // Field row: the task's properties (label over a value that reads as text at rest), then its actions.
    const topic = c.group_by === 'topic'
      ? `<span class="f"><span class="flab">Topic</span><button type="button" class="fv${t.topic_id ? '' : ' is-none'}" data-act="pick-topic" data-id="${id}"><span>${esc(t.topic_id ? gname(c, 'T|' + t.topic_id) : 'Sin topic')}</span></button></span>` : '';
    const projName = t.project || gname(c, gkey({ group_by: 'project' }, t));
    return `<div class="blk" data-block="${id}">
      ${propSection(c, t)}${desc}
      <ul class="checks">${checks}<li class="ckr"><span class="ck-sp"></span><input class="ck-in" data-cknew="1" data-id="${id}" data-fk="cknew:${id}" placeholder="Añadir paso" aria-label="Añadir paso" autocomplete="off" value="${esc(ui.ckNew[t.id] || '')}"></li></ul>
      <div class="flds">
        <div class="props" data-n="${topic ? 4 : 3}">
          <label class="f"><span class="flab">Estado</span><select class="fv" data-act="status" data-id="${id}" data-fk="status:${id}">${statuses.map((s) => `<option value="${esc(s)}"${s === t.status ? ' selected' : ''}>${esc(statusLabel(s))}</option>`).join('')}</select></label>
          <label class="f fd${due ? '' : ' is-empty'}"><span class="flab">Fecha</span><span class="fdw"><input type="date" class="fv" data-act="due" data-id="${id}" data-fk="due:${id}" value="${esc(String(due || '').slice(0, 10))}"><span class="fe" aria-hidden="true">Sin fecha</span></span></label>
          ${topic}
          <span class="f"><span class="flab">Proyecto</span><button type="button" class="fv${projName === 'Sin proyecto' ? ' is-none' : ''}" data-act="pick-project" data-id="${id}"><span>${esc(projName)}</span></button></span>
        </div>
        <div class="acts">
          <button type="button" class="fbtn" data-act="focus" data-id="${id}" aria-pressed="${!!t.focused}">${t.focused ? 'Quitar foco' : 'Poner en foco'}</button>
          <button type="button" class="fbtn" data-act="star" data-id="${id}" aria-pressed="${!!t.starred}">${t.starred ? 'Quitar estrella' : 'Estrella'}</button>
          <button type="button" class="fbtn" data-act="move" data-id="${id}" aria-haspopup="dialog">Mover</button>
        </div>
      </div>${activitySection(c, t)}
      <div class="thread-line">${threadLine(c, t)}</div>${pending ? '<div class="pending-draft">Borrador sin guardar · <button type="button" data-retry-write>Reintentar</button></div>' : ''}
    </div>`;
  }

  /* Topic and project picker */
  function pickerItems(c, mode, q, cur, { none = false, rename = null } = {}) {
    const nq = norm(q.trim());
    const pool = [...new Set(['week', prefs.h])].flatMap((h) => c.horizons[h]);
    const actT = new Set(pool.filter((t) => t.topic_id).map((t) => t.topic_id));
    const actP = new Set(pool.filter((t) => mode === 'project' || c.group_by !== 'topic' || !t.topic_id).map((t) => t.project_id).filter((x) => x != null));
    const items = [];
    if (mode !== 'project' && c.group_by === 'topic') {
      c.topics.forEach((tp) => items.push({ key: 'T|' + tp.id, kind: 'Topic', name: topicName(c,tp), active: actT.has(tp.id) }));
    }
    if (mode !== 'topic') {
      c.projects.forEach((p) => items.push({ key: 'P|' + p.id, kind: 'Proyecto', name: p.name, active: actP.has(p.id) }));
    }
    let list = nq ? items.filter((x) => norm(x.name).includes(nq)) : items.slice();
    list.sort((a, b) => (b.active - a.active) || cmpArr(orderIdx(c, a.key), orderIdx(c, b.key)) || a.name.localeCompare(b.name, 'es'));
    list = list.map((x) => ({ ...x, current: x.key === cur }));
    if (none && !nq) list.unshift({ key: 'none', name: 'Sin topic', kind: '' });
    const canCreate = c.group_by === 'topic' && mode !== 'project';
    if (canCreate && nq && !c.topics.some((tp) => norm(tp.name) === nq)) list.push({ key: 'new', name: q.trim(), kind: 'Crear topic', create: true });
    if (rename && !nq) list.push({ key: 'rename', name: `Renombrar «${rename}»`, kind: '' });
    return { list, total: items.length };
  }
  function pickSpec(p, c) {
    const L = p.id ? locate(p.id) : null;
    const tKey = (tid) => (tid ? 'T|' + tid : null);
    if (p.kind === 'thread') return { mode: 'thread' };
    if (p.kind === 'topic') return { mode: 'topic', cur: tKey(L.t.topic_id), none: !!L.t.topic_id, rename: L.t.topic_id ? gname(c, 'T|' + L.t.topic_id) : null };
    if (p.kind === 'project') return { mode: 'project', cur: 'P|' + L.t.project_id };
    if (p.kind === 'move') {
      if (p.sub === 'topic') return { mode: 'topic', cur: tKey(L.t.topic_id), none: !!L.t.topic_id };
      if (p.sub === 'project') return { mode: 'project', cur: 'P|' + L.t.project_id };
      return null;
    }
    const a = ui.ctxAdd[p.ctx] || { topic: null, project: null };
    if (p.pick === 'topic') return { mode: 'topic', cur: tKey(a.topic), none: !!a.topic };
    if (p.pick === 'project') { const pl = ctxPlace(c, a); return { mode: 'project', cur: pl.projectId == null ? null : 'P|' + pl.projectId }; }
    return { mode: 'group', cur: null };
  }
  function pickerHtml(p, c, spec) {
    const { list } = spec.mode === 'thread'
      ? { list: p.projects.filter(x => norm(x.name + ' ' + x.path).includes(norm(p.q.trim()))) }
      : pickerItems(c, spec.mode, p.q, spec.cur, spec);
    p.items = list;
    if (p.idx >= list.length) p.idx = Math.max(0, list.length - 1);
    const ph = p.rename ? 'Nuevo nombre del topic'
      : spec.mode === 'topic' ? 'Buscar o crear topic' : (spec.mode === 'group' && c.group_by === 'topic' ? 'Buscar topic o proyecto' : 'Buscar proyecto');
    const opts = list.map((x, i) => `<li role="option" id="pk-${i}" data-pact="pick" data-i="${i}" aria-selected="${i === p.idx}"${x.current ? ' aria-current="true"' : ''}><span>${esc(x.name)}${x.path ? `<small class="pk-path">${esc(x.path)}</small>` : ''}</span><span class="k">${x.current ? (spec.mode === 'thread' ? 'último' : 'actual') : (spec.mode === 'group' || x.create ? esc(x.kind) : '')}</span></li>`).join('');
    const hint = p.rename ? '<div class="pk-hint">Enter guarda · Esc cancela</div>'
      : (!list.length ? '<div class="pk-hint">Nada coincide.</div>' : '');
    return `<input class="pk-in" data-fk="pk" role="combobox" aria-expanded="true" aria-controls="pk-list" aria-activedescendant="${list.length && !p.rename ? 'pk-' + p.idx : ''}" placeholder="${esc(ph)}" autocomplete="off" value="${esc(p.q)}">
        ${p.rename ? '' : `<ul class="pk" id="pk-list" role="listbox">${opts}</ul>`}${hint}`;
  }

  /* ---------- popovers ---------- */
  function openPop(kind, opts) {
    ui.pop = { kind, q: '', idx: 0, sheet: kind !== 'menu' && coarse(), rename: false, ...opts };
    renderPop(true);
  }
  /* The touch sheet is modal: the page behind it is inert while it is open. */
  function setInert(on) {
    $('#app').inert = on;
    $('#toast').inert = on;
  }
  function closePop(restore = true) {
    if (!ui.pop) return;
    const p = ui.pop;
    ui.pop = null;
    $('#pop-host').innerHTML = '';
    setInert(false);
    if (restore) {
      const row = p.id && document.querySelector(`.row[data-id="${CSS.escape(p.id)}"]`);
      // A sheet gives focus back to the row's handle; the desktop popover to the row.
      const handle = row && p.sheet ? $('.mv', row) : null;
      if (handle) handle.focus({ preventScroll: true });
      else if (row) row.focus({ preventScroll: true });
      else if (p.anchor && document.contains(p.anchor)) p.anchor.focus({ preventScroll: true });
    }
  }
  function renderPop(first = false) {
    const host = $('#pop-host');
    const p = ui.pop;
    if (!p) { host.innerHTML = ''; setInert(false); return; }
    const c = p.id ? locate(p.id)?.c : ctxById(p.ctx);
    if (p.kind !== 'menu' && !c) { closePop(false); return; }
    let html = '';
    if (p.kind === 'menu') {
      html = `<div class="pop menu" role="menu" aria-label="Más acciones" tabindex="-1">
        <button type="button" role="menuitem" data-pact="undo"${history.length ? '' : ' aria-disabled="true"'}>Deshacer el último cambio</button>
</div>`;
    } else {
      const L = p.id ? locate(p.id) : null;
      const pickT = { topic: 'Topic', project: 'Proyecto', group: 'Grupo', thread: 'Proyecto de T3' };
      const title = p.kind === 'move' ? 'Mover tarea' : p.kind === 'create' ? `${pickT[p.pick]} de la nueva tarea` : pickT[p.kind];
      let body;
      if (p.kind === 'move') {
        // Horizon, then the task's place: Topic and Proyecto at work, Proyecto in personal. A chip opens its picker.
        const subs = c.group_by === 'topic' ? ['topic', 'project'] : ['project'];
        const rows = subs.map((sub) => {
          const val = sub === 'topic' ? (L.t.topic_id ? gname(c, 'T|' + L.t.topic_id) : 'Sin topic') : projName(c, L.t);
          const open = p.sub === sub;
          return `<div class="mvr"><span class="pl" id="mvl-${sub}">${pickT[sub]}</span><button type="button" class="chip" data-pact="sub" data-sub="${sub}" aria-expanded="${open}" aria-labelledby="mvl-${sub} mvv-${sub}"><span id="mvv-${sub}">${esc(val)}</span>${ICON.chev}</button></div>${open ? `<div class="mvp">${pickerHtml(p, c, pickSpec(p, c))}</div>` : ''}`;
        }).join('');
        if (!p.sub) p.items = [];
        // Position inside the group, only where the order is kept (Hoy and Semana). Same panel on every device.
        let pos = '';
        if ((L.h === 'today' || L.h === 'week') && !(showStarred && L.t.starred && !isClosed(L.t))) {
          const sib = siblings(L);
          const at = sib.indexOf(L.i);
          const off = (end) => (end ? ' aria-disabled="true"' : '');
          pos = `<div class="mvr"><span class="pl" id="mvl-pos">Posición</span><div class="pos" role="group" aria-labelledby="mvl-pos"><button type="button" data-pact="pos" data-dir="-1" data-fk="pos:up"${off(at <= 0)}>Subir</button><button type="button" data-pact="pos" data-dir="1" data-fk="pos:down"${off(at >= sib.length - 1)}>Bajar</button></div></div>`;
        }
        body = `<div class="pl">Horizonte</div><div class="hz">${H.map((h, i) => `<button type="button" data-pact="hz" data-h="${h}" aria-pressed="${L && L.h === h}">${HL[h]}<kbd>${i + 1}</kbd></button>`).join('')}</div>${rows}${pos}`;
      } else {
        body = `<div class="pl">${esc(p.kind === 'create' ? pickT[p.pick] : title)}</div>${pickerHtml(p, c, pickSpec(p, c))}`;
      }
      html = `${p.sheet ? '<div class="scrim" data-pact="close"></div>' : ''}<div class="pop${p.sheet ? ' is-sheet' : ''}" role="dialog"${p.sheet ? ' aria-modal="true"' : ''} aria-label="${esc(title)}" tabindex="-1" data-pop="${p.kind}">
        ${body}</div>`;
    }
    const prevFocus = document.activeElement && host.contains(document.activeElement) ? document.activeElement.dataset.fk : null;
    const sel = prevFocus ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
    host.innerHTML = html;
    const pop = $('.pop', host);
    setInert(!!p.sheet);
    if (p.sheet) {
      pop.style.maxHeight = Math.round(window.innerHeight * 0.75) + 'px';
    } else {
      // The row was re-rendered (after Subir or Bajar): anchor to its new handle.
      if (p.kind === 'move' && p.id && !(p.anchor && document.contains(p.anchor))) {
        p.anchor = document.querySelector(`.row[data-id="${CSS.escape(p.id)}"] .mv`) || p.anchor;
      }
      positionPop(pop, p.anchor);
    }
    const inp = $('.pk-in', pop);
    const again = prevFocus && pop.querySelector(`[data-fk="${CSS.escape(prevFocus)}"]`);
    if (again) {
      again.focus({ preventScroll: true });
      if (again === inp) { try { inp.setSelectionRange(sel[0], sel[1]); } catch (e) { /* ignore */ } }
    } else if (first) {
      if (p.kind === 'move' || p.kind === 'menu') pop.focus({ preventScroll: true });
      else if (inp) inp.focus({ preventScroll: true });
    }
    const act = $('.pk [aria-selected="true"]', pop);
    const lst = $('.pk', pop);
    if (act && lst) {
      if (act.offsetTop < lst.scrollTop) lst.scrollTop = act.offsetTop;
      else if (act.offsetTop + act.offsetHeight > lst.scrollTop + lst.clientHeight) lst.scrollTop = act.offsetTop + act.offsetHeight - lst.clientHeight;
    }
  }
  function positionPop(pop, anchor) {
    const vw = document.documentElement.clientWidth;
    const w = pop.offsetWidth;
    const r = anchor && document.contains(anchor) ? anchor.getBoundingClientRect() : { left: 12, right: 12 + w, top: 60, bottom: 60 };
    let left = Math.min(Math.max(12, r.left), vw - w - 12);
    if (left < 12) left = 12;
    let top = r.bottom + 4;
    const hgt = pop.offsetHeight;
    if (top + hgt > window.innerHeight && r.top - hgt - 4 > 0) top = r.top - hgt - 4;
    pop.style.left = left + window.scrollX + 'px';
    pop.style.top = top + window.scrollY + 'px';
  }
  function openSub(sub) {
    const p = ui.pop;
    if (!p || p.kind !== 'move') return;
    p.sub = sub; p.q = ''; p.idx = 0; p.rename = false;
    renderPop();
    const inp = $('.pk-in');
    if (inp) inp.focus({ preventScroll: true });
  }
  function closeSub() {
    const p = ui.pop;
    if (!p || !p.sub) return;
    const sub = p.sub;
    p.sub = null; p.q = ''; p.idx = 0;
    renderPop();
    const b = $(`.pop [data-sub="${sub}"]`);
    if (b) b.focus({ preventScroll: true });
  }
  function choosePick(i) {
    const p = ui.pop;
    const item = p && p.items && p.items[i];
    if (!item) return;
    if (p.kind === 'thread') {
      threadChoices.set(p.id, item); threadAsk = p.id; closePop(false); render(); focusFk('thread-no:' + p.id); return;
    }
    if (item.key === 'rename') { p.rename = true; const L = locate(p.id); p.q = gname(L.c, 'T|' + L.t.topic_id); renderPop(); $('.pk-in').focus(); $('.pk-in').select(); return; }
    if (p.kind === 'create') {
      const cid = p.ctx;
      const a = ui.ctxAdd[cid] || null;
      closePop(false);
      if (item.create) mutate(() => { const tid = createTopic(ctxById(cid), item.name); if (a) a.topic = tid; }, `Topic creado: ${item.name}`);
      else if (a && item.key === 'none') a.topic = null;
      else if (a && item.key[0] === 'T') a.topic = parseKey(item.key).raw;
      else if (a) a.project = parseKey(item.key).raw;
      render();
      focusFk('ccnew:' + cid);
      return;
    }
    const id = p.id;
    const sub = p.sub;
    closePop(false);
    if (item.current) { focusRow(id); return; }
    if (p.kind === 'move') {
      // Topic and project are separate choices: one never changes the other.
      if (sub === 'topic') {
        if (item.key === 'none') setTopic(id, null);
        else if (item.create) mutate(() => { const L = locate(id); L.t.topic_id = createTopic(L.c, item.name); }, `Movida a ${item.name}`);
        else setTopic(id, parseKey(item.key).raw);
      } else if (sub === 'project') {
        moveProject(id, parseKey(item.key).raw);
      }
    } else if (p.kind === 'topic') {
      if (item.key === 'none') mutate(() => { locate(id).t.topic_id = null; }, 'Topic quitado');
      else if (item.create) mutate(() => { const L = locate(id); L.t.topic_id = createTopic(L.c, item.name); }, `Topic: ${item.name}`);
      else mutate(() => { locate(id).t.topic_id = parseKey(item.key).raw; }, `Topic: ${item.name}`);
    } else if (p.kind === 'project') {
      mutate(() => { const L = locate(id); setProject(L.c, L.t, parseKey(item.key).raw); }, `Proyecto: ${item.name}`);
    }
    focusRow(id);
  }

  /* ---------- drafts ---------- */
  /* An open field (title, description, checklist item, date) keeps its text in ui, so a re-render never
   * drops it, and it is saved before any other action changes the data. Composers keep their drafts. */
  const hasDrafts = () => !!(ui.editTitle || ui.descEdit || ui.dueDraft || Object.keys(ui.ckDraft).length);
  /* Take the open drafts out of ui, except the one the user is still in (`keep`, an element). */
  function takeDrafts(keep) {
    const k = keep instanceof Element ? keep : null;
    const d = { title: null, desc: null, due: null, ck: [] };
    if (ui.editTitle && !(k && k.closest('.title-in'))) { d.title = ui.editTitle; ui.editTitle = null; }
    if (ui.descEdit && !(k && k.closest('.desc-in'))) { d.desc = { id: ui.descEdit, text: ui.descDraft }; ui.descEdit = null; ui.descDraft = null; }
    if (ui.dueDraft && !(k && k.matches('[data-act="due"]'))) { d.due = ui.dueDraft; ui.dueDraft = null; }
    const own = k && k.dataset && k.dataset.ck !== undefined ? `${k.dataset.id}:${k.dataset.k}` : null;
    for (const key of Object.keys(ui.ckDraft)) {
      if (key === own) continue;
      const cut = key.lastIndexOf(':');
      d.ck.push({ id: key.slice(0, cut), k: key.slice(cut + 1), text: ui.ckDraft[key] });
      delete ui.ckDraft[key];
    }
    return d;
  }
  /* Write taken drafts into the data. Returns whether the data changed. */
  function applyDrafts(d) {
    let changed = false;
    if (d.title) {
      const L = locate(d.title.id);
      const v = d.title.draft.replace(/\s+/g, ' ').trim();
      if (L && v && v !== L.t.title) { L.t.title = v; changed = true; }
    }
    if (d.desc && d.desc.text != null) {
      const L = locate(d.desc.id);
      if (L && d.desc.text !== (L.t.body || '')) { L.t.body = d.desc.text.trim() ? d.desc.text : null; changed = true; }
    }
    if (d.due) {
      const L = locate(d.due.id);
      if (L && (L.t.due_date || null) !== d.due.v) { L.t.due_date = d.due.v; changed = true; }
    }
    // Each item is found by its key at the moment it is saved, so removing one never shifts another.
    d.ck.forEach(({ id, k, text }) => {
      const L = locate(id);
      const i = L ? L.t.checklist.findIndex((x) => x._k === k) : -1;
      const it = i >= 0 ? L.t.checklist[i] : null;
      if (!it) return;
      const v = text.trim();
      if (!v) { L.t.checklist.splice(i, 1); changed = true; } else if (v !== it.text) { it.text = v; changed = true; }
    });
    return changed;
  }
  function pushHistory(snapshot, after = clone(data)) {
    history.push({before:snapshot, after});
    if (history.length > 60) history.shift();
  }
  function flushDrafts(keep) {
    if (!hasDrafts()) return false;
    const before = clone(data);
    const d = takeDrafts(keep);
    const taken = !!(d.title || d.desc || d.due || d.ck.length);
    if (applyDrafts(d)) { pushHistory(before); persistDiff(before, clone(data)); }
    return taken;
  }
  function mutate(fn, msg, options = {}) {
    if (data.contexts.some(c => !writable(c) && (document.activeElement?.closest('[data-ctx]')?.dataset.ctx === c.id))) return;
    flushDrafts(document.activeElement);
    const before = clone(data);
    fn();
    const after = clone(data);
    const creates = after.contexts.some(c => {
      const prior = before.contexts.find(x => x.id === c.id);
      return c.topics.length > prior.topics.length || TASK_BUCKETS.some(h => c.horizons[h].some(t => !TASK_BUCKETS.some(k => prior.horizons[k].some(x => x.id === t.id))));
    });
    if (!creates) pushHistory(before, after);
    persistDiff(before, after, options);
    render();
    if (msg) toast(msg, !creates);
  }
  function undo() {
    if (!history.length) { toast('No hay nada que deshacer'); return; }
    // An answered proposal is undone through its own routes; one whose line has left the screen is skipped.
    while (history.length && history[history.length - 1].kind === 'proposal') {
      const top = history[history.length - 1];
      if (['applied', 'dismissed'].includes(ui.settled[top.taskId]?.verb)) { undoAnswer(top.taskId); return; }
      history.pop();
    }
    if (!history.length) { toast('No hay nada que deshacer'); return; }
    const drafts = takeDrafts(null), change = history.pop();
    const current = clone(data);
    for (const c of change.after.contexts) {
      const old = change.before.contexts.find(x => x.id === c.id), target = ctxById(c.id);
      if (!target) continue;
      for (const tp of c.topics) {
        const was=old.topics.find(x=>x.id===tp.id), now=target.topics.find(x=>x.id===realId(tp.id));
        if(was && now && was.name!==tp.name)now.name=was.name;
      }
      for(const h of TASK_BUCKETS) for(const t of c.horizons[h]) {
        const was=TASK_BUCKETS.flatMap(k=>old.horizons[k].map(x=>({t:x,h:k}))).find(x=>realId(x.t.id)===realId(t.id));
        const now=locate(realId(t.id));
        if(!was || !now)continue;
        for(const field of ['title','status','body','due_date','starred','focused','topic_id','project_id','project','checklist']) {
          if(JSON.stringify(was.t[field])!==JSON.stringify(t[field]))now.t[field]=clone(was.t[field] ?? null);
        }
        const oldIndex=old.horizons[was.h].indexOf(was.t), newIndex=c.horizons[h].indexOf(t);
        if(was.h!==h || (keepsOrder(h) && oldIndex!==newIndex)) {
          now.c.horizons[now.h].splice(now.i,1);
          now.c.horizons[was.h].splice(oldIndex,0,now.t);
        }
      }
    }
    persistDiff(current, clone(data), {restoringFocus:true});
    const before=clone(data);
    if(applyDrafts(drafts)) {pushHistory(before);persistDiff(before,clone(data));}
    render();toast('Cambio deshecho');
  }
  function setProject(c, t, pid) {
    t.project_id = pid;
    const p = c.projects.find((x) => x.id === pid);
    if (p) t.project = p.name;
  }
  function createTopic(c, name) {
    const id = 'topic:nuevo-' + Date.now().toString(36) + '-' + (seq++);
    c.topics.push({ id, name });
    return id;
  }
  function applyGroup(c, t, key) {
    const { kind, raw } = parseKey(key);
    if (kind === 'T') { t.topic_id = raw; return; }
    if (!raw.startsWith('~')) setProject(c, t, raw);
    if (c.group_by === 'topic') t.topic_id = null;
  }
  /* The notice of a move to a group: a topic keeps the project; a project group at work means "no topic". */
  const moveMsg = (c, key) => `Movida a ${gname(c, key)}${key[0] === 'P' && c.group_by === 'topic' ? ', sin topic' : ''}`;
  const projName = (c, t) => t.project || gname(c, gkey({ group_by: 'project' }, t));
  function setGroup(id, key) {
    const L = locate(id);
    if (!L || gkey(L.c, L.t) === key) return;
    mutate(() => { const M = locate(id); applyGroup(M.c, M.t, key); }, moveMsg(L.c, key));
  }
  /* Topic and project are separate: changing one never changes the other. */
  function setTopic(id, topicId) {
    const L = locate(id);
    if (!L || (L.t.topic_id || null) === topicId) return;
    mutate(() => { locate(id).t.topic_id = topicId; }, topicId ? `Movida a ${gname(L.c, 'T|' + topicId)}` : `Movida a ${projName(L.c, L.t)}, sin topic`);
  }
  function moveProject(id, pid) {
    const L = locate(id);
    if (!L || L.t.project_id === pid) return;
    const name = gname(L.c, 'P|' + pid);
    mutate(() => { const M = locate(id); setProject(M.c, M.t, pid); }, L.c.group_by === 'topic' && L.t.topic_id ? `Proyecto: ${name}` : `Movida a ${name}`);
  }
  function moveH(id, h) {
    const L = locate(id);
    if (!L || L.h === h) return;
    if (ui.open && ui.open.id === id && ui.open.where === 'list') ui.open = null;
    mutate(() => { const M = locate(id); M.c.horizons[M.h].splice(M.i, 1); M.c.horizons[h].push(M.t); }, `Movida a ${HL[h]}`);
  }
  /* The backend keeps an order only in Hoy and Semana. */
  const keepsOrder = (h) => h === 'today' || h === 'week';
  function placeAt(id, targetId, after) {
    const L = locate(id), T = locate(targetId);
    if (!L || !T || L.c !== T.c || L.h !== T.h || id === targetId || !keepsOrder(L.h)) return;
    const key = gkey(T.c, T.t);
    const same = gkey(L.c, L.t) === key;
    mutate(() => {
      const M = locate(id), N = locate(targetId);
      if (!same) applyGroup(M.c, M.t, key);
      const arr = M.c.horizons[M.h];
      arr.splice(arr.indexOf(M.t), 1);
      arr.splice(arr.indexOf(N.t) + (after ? 1 : 0), 0, M.t);
    }, same ? 'Orden cambiado' : moveMsg(L.c, key));
  }
  /* Indexes, in the horizon's list, of the tasks shown in the same group and done state as L. */
  function siblings(L) {
    const arr = L.c.horizons[L.h];
    const k = gkey(L.c, L.t), closed = isClosed(L.t);
    return arr.map((t, i) => i).filter((i) => gkey(L.c, arr[i]) === k && isClosed(arr[i]) === closed);
  }
  function reorder(id, dir) {
    const L = locate(id);
    if (!L || !keepsOrder(L.h) || (showStarred && L.t.starred && !isClosed(L.t))) return; // Próxima and Después keep the list's own order: nothing to do.
    const sib = siblings(L);
    const pos = sib.indexOf(L.i), np = pos + dir;
    if (np < 0 || np >= sib.length) return;
    mutate(() => { const a = L.c.horizons[L.h]; const j = sib[np]; [a[L.i], a[j]] = [a[j], a[L.i]]; });
  }
  function toggleDone(id) {
    const L = locate(id);
    if (!L) return;
    const was = isClosed(L.t);
    mutate(() => {
      const t = locate(id).t;
      if (was) { t.status = t._prev && !CLOSED.has(t._prev) ? t._prev : defaultOpenStatus(); delete t._prev; }
      else { t._prev = t.status; t.status = 'done'; }
    }, was ? 'Reabierta' : 'Terminada');
  }
  function focusedTask() {
    return allTasks().filter(x=>x.t.focused).sort((a,b)=> {
      const started=x=>x.t._focusStarted ?? x.c.focus?.timing?.[x.t.server_id]?.started_at ?? 0;
      return started(b)-started(a);
    })[0];
  }
  function setFocus(id, on) {
    const chosen=locate(id);
    if(!chosen || !writable(chosen.c))return;
    mutate(() => {
      if(on)allTasks().filter(x=>writable(x.c)).forEach(({t})=>{t.focused=false;});
      chosen.t.focused=on;
      if(on)chosen.t._focusStarted=Date.now()/1000;
    }, on ? 'En foco' : 'Foco quitado');
  }
  /* Where a task created in a group goes: a topic takes its most used project; a project group, that project. */
  function keyPlace(c, key) {
    const { kind, raw } = parseKey(key);
    return kind === 'T' ? { topicId: raw, projectId: topicProject(c, raw) } : { topicId: null, projectId: raw };
  }
  function createTask(ctxId, topicId, projectId, title) {
    const c = ctxById(ctxId);
    store.set('outline.group.' + ctxId, JSON.stringify({topic: topicId, project: projectId}));
    const t = { id: 'nueva_' + Date.now().toString(36) + '_' + (seq++), title, status: defaultOpenStatus(), project_id: null, project: '', topic_id: topicId || null, due_date: null, starred: false, focused: false, checklist: [], body: null };
    if (projectId != null) {
      if (String(projectId).startsWith('~')) t.project = String(projectId).slice(1);
      else setProject(c, t, projectId);
    }
    const key = gkey(c, t);
    const name = gname(c, key);
    // The group shows the new task even where groups start collapsed.
    prefs.col[colKey(c, prefs.h, key)] = false;
    savePrefs();
    // A search that would hide the new task is cleared, and the notice says so.
    const q = norm(ui.search.trim());
    const hidden = q && ![name, t.title, t.project].some((x) => norm(x).includes(q));
    if (hidden) { ui.search = ''; ui.searchOpen = false; }
    mutate(() => { ctxById(ctxId).horizons[prefs.h].push(t); }, `Creada en ${name}${hidden ? '. Se quitó la búsqueda' : ''}`);
  }

  /* ---------- render ---------- */
  const app = $('#app');
  function focusFk(fk) {
    const el = document.querySelector(`[data-fk="${CSS.escape(fk)}"]`);
    if (el) { el.focus({ preventScroll: false }); return true; }
    return false;
  }
  function focusRow(id) {
    ui.activeRow = id;
    const el = document.querySelector(`.row[data-id="${CSS.escape(id)}"]`);
    if (el) { syncRoving(); el.focus({ preventScroll: false }); }
  }
  function syncRoving() {
    const rows = $$('.row');
    if (!rows.length) return;
    let act = rows.find((r) => r.dataset.id === ui.activeRow);
    if (!act) act = rows[0];
    rows.forEach((r) => { r.tabIndex = r === act ? 0 : -1; });
    // A proposal's Aplicar and Descartar follow the row: Tab reaches them from the active row only.
    $$('.pp .pb').forEach((b) => { b.tabIndex = b.closest('.row') === act ? 0 : -1; });
  }
  let renderCount = 0;
  function render() {
    renderCount += 1;
    const q0=norm(ui.search.trim());
    for (const k of Object.keys(ui.adding)) {
      const ad = ui.adding[k];
      const c = ctxById(ad.ctx);
      if (!c) { delete ui.adding[k]; continue; }
      if (prefs.hidden[c.id] || prefs.min[c.id]) continue;
      const topicGone = ad.key[0] === 'T' && !c.topics.some((tp) => 'T|' + tp.id === ad.key);
      if (topicGone || !groupsFor(c, prefs.h, q0).some((g) => g.key === ad.key)) parkAdding(k);
    }
    for (const id of Object.keys(ui.ctxAdd)) {
      const ca = ui.ctxAdd[id];
      const c = ctxById(id);
      if (!c) delete ui.ctxAdd[id];
      else if (ca.topic && !c.topics.some((tp) => tp.id === ca.topic)) ca.topic = null;
    }
    const a = document.activeElement;
    let fk = a && a.dataset ? a.dataset.fk : null;
    if (fk && fk.startsWith('new:') && !ui.adding[fk.slice(4)] && ui.ctxAdd[a.dataset.ctx]) fk = 'ccnew:' + a.dataset.ctx;
    const selRange = a && typeof a.selectionStart === 'number' ? [a.selectionStart, a.selectionEnd] : null;
    const rows=$$('.row'), view={x:scrollX,y:scrollY};
    const anchor=view.y ? rows.find(r=>{
      const box=r.getBoundingClientRect();
      return box.top>0&&box.top<innerHeight&&!isClosed(locate(r.dataset.id)?.t || {});
    }) : null;
    const top = anchor?.getBoundingClientRect().top;
    const rowsBefore=rows.map(r=>r.dataset.id);
    const rowIdx = fk && fk.startsWith('row:') ? rowsBefore.indexOf(a.dataset.id) : -1;
    if (ui.open && !locate(ui.open.id)) ui.open = null;
    app.classList.toggle('is-two', twoCols() && !ui.queue && !batches.open);
    app.innerHTML = viewHeader() + viewFocus() + viewList();
    growCapture();
    $$('.capture-card textarea').forEach(autosize);
    applyAccess();
    loadDetails();
    syncRoving();
    $$('.desc.clamp').forEach((d) => {
      const more = d.nextElementSibling;
      if (more && more.classList.contains('desc-more') && d.scrollHeight <= d.clientHeight + 1) more.hidden = true;
    });
    const ti = $('.title-in');
    if (ti) autosize(ti);
    if (fk) {
      const el = document.querySelector(`[data-fk="${CSS.escape(fk)}"]`);
      if (el) {
        el.focus({ preventScroll: true });
        if (selRange && typeof el.setSelectionRange === 'function') { try { el.setSelectionRange(selRange[0], selRange[1]); } catch (e) { /* ignore */ } }
      } else if (rowIdx >= 0) {
        const rows = $$('.row');
        const next = rows[Math.min(rowIdx, rows.length - 1)];
        if (next) { ui.activeRow = next.dataset.id; syncRoving(); next.focus({ preventScroll: true }); }
      }
    }
    if (ui.pop) renderPop();
    const near=anchor && $(`.row[data-id="${CSS.escape(anchor.dataset.id)}"]`);
    if(view.y)scrollTo(view.x,near ? scrollY+near.getBoundingClientRect().top-top : view.y);
  }
  function autosize(el) { el.style.height = 'auto'; el.style.height = el.scrollHeight + 'px'; }

  let toastTimer = null;
  function toast(msg, undoable = false) {
    const el = $('#toast');
    el.innerHTML = `<span>${esc(msg)}</span>${undoable ? '<button type="button" data-act="undo">Deshacer</button>' : ''}`;
    el.classList.add('is-on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('is-on'), undoable ? 7000 : 3000);
  }

  /* ---------- title editing ---------- */
  function startTitle(id) {
    const L = locate(id);
    if (!L) return;
    flushDrafts(null);
    ui.editTitle = { id, draft: L.t.title };
    render();
    const ti = $('.title-in');
    if (ti) { ti.focus(); ti.setSelectionRange(ti.value.length, ti.value.length); }
  }
  function endTitle(save) {
    const e = ui.editTitle;
    if (!e) return;
    ui.editTitle = null;
    const L = locate(e.id);
    const v = e.draft.replace(/\s+/g, ' ').trim();
    if (save && L && v && v !== L.t.title) mutate(() => { locate(e.id).t.title = v; });
    else render();
    focusRow(e.id);
  }
  function startDesc(id) {
    const L = locate(id);
    if (!L) return;
    flushDrafts(null);
    ui.descEdit = id;
    ui.descDraft = L.t.body || '';
    render();
    const ta = $('.desc-in');
    if (ta) { ta.focus({ preventScroll: true }); ta.setSelectionRange(0, 0); ta.scrollTop = 0; }
  }
  function endDesc(save) {
    const id = ui.descEdit;
    if (!id) return;
    const v = ui.descDraft;
    ui.descEdit = null; ui.descDraft = null;
    const L = locate(id);
    if (save && L && v != null && v !== (L.t.body || '')) mutate(() => { locate(id).t.body = v.trim() ? v : null; });
    else render();
    focusFk('descv:' + id);
  }

  /* ---------- events ---------- */
  function toggleOpen(id, where = 'list') {
    flushDrafts(null);
    ui.open = ui.open && ui.open.id === id && ui.open.where === where ? null : { id, where };
    ui.activeRow = where === 'list' ? id : ui.activeRow;
    render();
    if (where === 'list') focusRow(id);
  }
  function startAdd(ctx, key) {
    closeEmpty(null);
    const k = addKey(ctx, key);
    if (!ui.adding[k]) ui.adding[k] = { ctx, key, draft: '' };
    const c = ctxById(ctx);
    prefs.col[colKey(c, prefs.h, key)] = false;
    if (prefs.min[ctx]) prefs.min[ctx] = false;
    savePrefs();
    render();
    focusFk('new:' + k);
  }
  function openCtxAdd(ctx) {
    closeEmpty(null, ctx);
    if (!ui.ctxAdd[ctx]) { let saved = {}; try { saved = JSON.parse(store.get('outline.group.' + ctx) || '{}'); } catch {} ui.ctxAdd[ctx] = { ctx, topic: saved.topic || null, project: saved.project || null, draft: '' }; }
    if (prefs.min[ctx]) { prefs.min[ctx] = false; savePrefs(); }
    render();
    focusFk('ccnew:' + ctx);
  }
  /* Escape discards a composer: that is what the user asked for. */
  function closeCtxAdd(ctx) {
    delete ui.ctxAdd[ctx];
    render();
    const b = document.querySelector(`.band-add[data-ctx="${CSS.escape(ctx)}"]`);
    if (b) b.focus({ preventScroll: true });
  }
  function closeGroupAdd(k) {
    const a = ui.adding[k];
    delete ui.adding[k];
    render();
    const b = a && document.querySelector(`.gh-add[data-ctx="${CSS.escape(a.ctx)}"][data-key="${CSS.escape(a.key)}"]`);
    if (b) b.focus({ preventScroll: true });
  }
  /* An empty composer closes when the pointer or the focus goes elsewhere (`el`: where it went). One that
   * holds text never closes by itself. `keepCtx`: a context composer about to be reopened keeps its group. */
  function closeEmpty(el, keepCtx = null) {
    const inAdd = el && el.closest && el.closest('.newrow') ? el.closest('.newrow').dataset.add : null;
    const inCc = el && el.closest && el.closest('.cc') ? el.closest('.cc').dataset.ctx : null;
    const inPop = !!(el && el.closest && el.closest('#pop-host'));
    let changed = false;
    for (const k of Object.keys(ui.adding)) {
      if (k !== inAdd && !hasText(ui.adding[k])) { delete ui.adding[k]; changed = true; }
    }
    for (const id of Object.keys(ui.ctxAdd)) {
      if (id !== inCc && id !== keepCtx && !inPop && !hasText(ui.ctxAdd[id])) { delete ui.ctxAdd[id]; changed = true; }
    }
    return changed;
  }
  /* A pointer press moves focus out of a field before the click lands. Nothing re-renders in between,
   * so the click reaches the control it was aimed at; the click itself saves the open drafts first. */
  let pointerDown = false;
  let dueKeyed = false; // the date field was last edited from the keyboard
  let clickSeq = 0;
  document.addEventListener('pointerdown', () => { pointerDown = true; }, true);
  const pointerRelease = () => { setTimeout(() => { pointerDown = false; }, 0); };
  document.addEventListener('pointerup', pointerRelease, true);
  document.addEventListener('pointercancel', pointerRelease, true);

  document.addEventListener('click', (e) => {
    clickSeq += 1;
    const n = renderCount;
    const tg = e.target instanceof Element ? e.target : null;
    let stale = false;
    // Undo handles open drafts itself; a native picker (select, date) saves them on its change.
    if (tg && !tg.closest('[data-act="undo"], [data-pact="undo"], select, input[type="date"]')) stale = flushDrafts(tg);
    if (tg && closeEmpty(tg)) stale = true;
    // Re-render after the click finishes, so a checkbox still gets its change event.
    if (stale) setTimeout(() => { if (renderCount === n) render(); }, 0);
    onClick(e);
  });
  function onClick(e) {
    const t = e.target;
    // popover internals
    const pa = t.closest('[data-pact]');
    if (pa && ui.pop) {
      const k = pa.dataset.pact;
      if (k === 'close') closePop();
      else if (k === 'hz') { const id = ui.pop.id; closePop(false); moveH(id, pa.dataset.h); focusRowNear(id); }
      else if (k === 'pick') choosePick(+pa.dataset.i);
      else if (k === 'pos') { if (pa.getAttribute('aria-disabled') !== 'true') reorder(ui.pop.id, +pa.dataset.dir); }
      else if (k === 'sub') { if (ui.pop.sub === pa.dataset.sub) closeSub(); else openSub(pa.dataset.sub); }
      else if (k === 'undo') { if (pa.getAttribute('aria-disabled') === 'true') return; closePop(false); undo(); }
      else if (k === 'removed-reset') { closePop(false); /* prototype reset removed */ }
      return;
    }
    if (ui.pop && !t.closest('.pop')) {
      const opener = t.closest('[data-act="menu"]');
      closePop(false);
      if (opener) return;
    }
    const tab = t.closest('.tabs [data-h]');
    if (tab) { setHorizon(tab.dataset.h); return; }
    const el = t.closest('[data-act]');
    const act = el ? el.dataset.act : null;
    const id = el ? el.dataset.id : null;
    switch (act) {
      case 'batches': batches.open = !batches.open; leaveQueue(); render(); if (batches.open) loadBatches(); return;
      case 'batch-retry': loadBatches(el.dataset.ctx); return;
      case 'batch-detail': { const s=batchState(el); s.expanded.has(+el.dataset.index) ? s.expanded.delete(+el.dataset.index) : s.expanded.add(+el.dataset.index); render(); return; }
      case 'batch-dismiss': batchState(el).ask=true; render(); focusFk('batch-no:'+el.dataset.key); return;
      case 'batch-no': batchState(el).ask=false; render(); return;
      case 'batch-yes': resolveBatch(el, 'dismiss'); return;
      case 'batch-apply': resolveBatch(el, 'apply'); return;
      case 'menu': openPop('menu', { anchor: el }); return;
      case 'search-open': ui.searchOpen = true; render(); focusFk('search'); return;
      case 'search-close': ui.search = ''; ui.searchOpen = false; render(); $('[data-act="search-open"]').focus(); return;
      case 'band': {
        const cid = el.dataset.ctx;
        // Its composers stay, with their text and group, and are shown again when it opens.
        prefs.min[cid] = !prefs.min[cid]; savePrefs();
        render(); return;
      }
      case 'hide': {
        // Hiding is done on the context and leaves one line to bring it back.
        const cid = el.dataset.ctx;
        prefs.hidden[cid] = true; savePrefs();
        render(); focusFk('show:' + cid); return;
      }
      case 'show': {
        const cid = el.dataset.ctx;
        delete prefs.hidden[cid]; savePrefs();
        render();
        const b = document.querySelector(`.band[data-ctx="${CSS.escape(cid)}"]`);
        if (b) b.focus({ preventScroll: true });
        return;
      }
      case 'group': {
        const c = ctxById(el.dataset.ctx);
        const doneOnly = !!el.closest('.grp.is-quiet');
        prefs.col[colKey(c, prefs.h, el.dataset.key)] = !isCollapsed(c, prefs.h, el.dataset.key, doneOnly);
        savePrefs(); render(); return;
      }
      case 'add': startAdd(el.dataset.ctx, el.dataset.key); return;
      case 'ctx-add': openCtxAdd(el.dataset.ctx); return;
      case 'cc-pick': openPop('create', { ctx: el.dataset.ctx, pick: el.dataset.pick, anchor: el }); return;
      case 'done-list': { const dk = el.dataset.dk; ui.doneOpen.has(dk) ? ui.doneOpen.delete(dk) : ui.doneOpen.add(dk); render(); return; }
      case 'edit-title': if (ui.editTitle && ui.editTitle.id === id) return; startTitle(id); return;
      case 'detail': toggleOpen(id); return;
      case 'star': mutate(() => { const x = locate(id).t; x.starred = !x.starred; }); return;
      case 'move': {
        const rid = id || el.closest('.row')?.dataset.id;
        if (drag && drag.moved) return;
        openPop('move', { id: rid, anchor: el });
        return;
      }
      case 'desc-edit': startDesc(id); return;
      case 'desc-more': ui.descFull.has(id) ? ui.descFull.delete(id) : ui.descFull.add(id); render(); return;
      case 'pick-topic': openPop('topic', { id, anchor: el }); return;
      case 'pick-project': openPop('project', { id, anchor: el }); return;
      case 'focus': setFocus(id, !locate(id).t.focused); return;
      case 'focus-open': toggleOpen(id, 'focus'); return;
      case 'focus-clear': setFocus(id, false); return;
      case 'undo': undo(); return;
      case 'prop-apply': answer(id, 'apply'); return;
      case 'prop-dismiss': answer(id, 'dismiss'); return;
      case 'prop-undo': undoAnswer(id); return;
      case 'queue': toggleQueue(); return;
      case 'queue-new': ui.queueOrder = null; render(); return;
      case 'act-toggle': prefs.activityCollapsed = !prefs.activityCollapsed; savePrefs(); render(); return;
      case 'act-more': if (ui.act[id]) ui.act[id].more = true; render(); return;
      case 'thread-new': askThread(id, el); return;
      case 'thread-no': threadChoices.delete(id); threadAsk = null; render(); focusFk('thread:' + id); return;
      case 'thread-yes': createThread(id); return;
      case 'comment-send': sendComment(id); return;
      case 'comment-del': ui.delAsk = el.dataset.cid; render(); focusFk('cdn:' + el.dataset.cid); return;
      case 'comment-del-no': { const cid = ui.delAsk; ui.delAsk = null; render(); focusFk('cd:' + cid); return; }
      case 'comment-del-yes': deleteComment(id, el.dataset.cid); return;
      default: break;
    }
    // A click anywhere else on a row opens or closes its block.
    const row = t.closest('.row');
    if (row && !t.closest('input,textarea,select,label,button,a')) toggleOpen(row.dataset.id);
  }

  function setHorizon(h) {
    if (!H.includes(h)) return;
    batches.open=false;
    flushDrafts(null);
    prefs.h = h; savePrefs();
    leaveQueue();
    ui.open = ui.open && ui.open.where === 'focus' ? ui.open : null;
    // Composers belong to the context, not to the horizon: they keep their text and group. A group
    // composer whose group is not shown open in this horizon becomes its context's composer.
    const q = norm(ui.search.trim());
    for (const k of Object.keys(ui.adding)) {
      const ad = ui.adding[k];
      const c = ctxById(ad.ctx);
      if (!c || prefs.hidden[c.id] || prefs.min[c.id]) continue;
      const g = groupsFor(c, h, q).find((x) => x.key === ad.key);
      if (!g || isCollapsed(c, h, ad.key, !g.open.length)) parkAdding(k);
    }
    render();
  }
  function focusRowNear(id) {
    if (document.querySelector(`.row[data-id="${CSS.escape(id)}"]`)) focusRow(id);
  }

  document.addEventListener('change', (e) => {
    const t = e.target;
    const act = t.dataset.act;
    const id = t.dataset.id;
    if (act === 'done') { toggleDone(id); return; }
    if (act === 'ck-toggle') {
      // The item that was clicked, by its key: a save in the same click may have removed another one.
      const k = t.dataset.k, on = t.checked;
      const L = locate(id);
      if (!L || !L.t.checklist.some((x) => x._k === k)) { render(); return; }
      mutate(() => { const it = locate(id).t.checklist.find((x) => x._k === k); if (it) it.done = on; });
      return;
    }
    if (act === 'status') { const v = t.value; mutate(() => { locate(id).t.status = v; }, `Estado: ${statusLabel(v)}`); return; }
    if (act === 'due') {
      const v = t.value || null;
      // Left by a pointer press: kept as a draft and saved by the click that follows. Typed from the
      // keyboard: every digit makes a valid date (year 0002, 0020…), so it stays a draft until Enter or
      // until focus leaves the field (see focusout). The system picker still saves at once.
      if (pointerDown || (dueKeyed && document.activeElement === t)) { ui.dueDraft = { id, v }; return; }
      ui.dueDraft = null;
      mutate(() => { locate(id).t.due_date = v; });
    }
    // A checklist item is saved from its draft when focus leaves it (see focusout) or on Enter.
  });

  /* Every checklist action finds its item by key inside the mutation, after any other draft was saved. */
  const ckIndex = (id, k) => { const L = locate(id); return L ? L.t.checklist.findIndex((x) => x._k === k) : -1; };
  function commitCheck(inp, viaEnter) {
    const id = inp.dataset.id, k = inp.dataset.k;
    delete ui.ckDraft[`${id}:${k}`];
    const L = locate(id);
    const i0 = ckIndex(id, k);
    if (i0 < 0) return;
    const v = inp.value.trim();
    if (!v && !viaEnter) { mutate(() => { const i = ckIndex(id, k); if (i >= 0) locate(id).t.checklist.splice(i, 1); }); return; }
    if (viaEnter) {
      const nk = newCk();
      mutate(() => { const cl = locate(id).t.checklist; const i = ckIndex(id, k); if (i < 0) return; if (v) cl[i].text = v; cl.splice(i + 1, 0, { text: '', done: false, _k: nk }); });
      focusFk(`ck:${id}:${nk}`);
      return;
    }
    if (v !== L.t.checklist[i0].text) mutate(() => { const i = ckIndex(id, k); if (i >= 0) locate(id).t.checklist[i].text = v; });
  }

  document.addEventListener('input', (e) => {
    const t = e.target;
    if(t.closest?.('.capture'))return;
    if (t.classList.contains('title-in') && ui.editTitle) { ui.editTitle.draft = t.value; autosize(t); return; }
    if (t.classList.contains('new-in')) { const ad = ui.adding[addKey(t.dataset.ctx, t.dataset.key)]; if (ad) ad.draft = t.value; return; }
    if (t.classList.contains('cc-in')) { const ca = ui.ctxAdd[t.dataset.ctx]; if (ca) ca.draft = t.value; return; }
    if (t.classList.contains('desc-in') && ui.descEdit === t.dataset.id) { ui.descDraft = t.value; return; }
    if (t.dataset.ck !== undefined) { ui.ckDraft[`${t.dataset.id}:${t.dataset.k}`] = t.value; return; }
    if (t.dataset.cknew) { ui.ckNew[t.dataset.id] = t.value; return; }
    if (t.classList.contains('cmt-in')) { ui.cmtDraft[t.dataset.id] = t.value; autosize(t); return; }
    if (t.dataset.fk === 'search') { ui.search = t.value; if(ui.search.trim())for(const c of visibleCtxs())loadLater(c.id); render(); return; }
    if (t.dataset.fk === 'pk' && ui.pop) { ui.pop.q = t.value; ui.pop.idx = 0; if (!ui.pop.rename) renderPop(); }
  });

  document.addEventListener('focusout', (e) => {
    const t = e.target;
    if(t.closest?.('.capture'))return;
    // Leaving a field. With a pointer pressed, the click that follows saves it (see the click handler).
    // Otherwise (keyboard, or a tap whose click comes in the same task) save one tick later, unless a
    // click already did.
    if (t.dataset && t.dataset.act === 'due') dueKeyed = false;
    const field = t.classList && (t.classList.contains('title-in') || t.classList.contains('desc-in') || t.classList.contains('ck-in') || (t.dataset.act === 'due' && ui.dueDraft));
    if (field && !t.dataset.ending && !pointerDown) {
      const seq = clickSeq;
      setTimeout(() => {
        if (clickSeq !== seq || !t.isConnected) return;
        if (t.classList.contains('title-in')) { if (ui.editTitle && ui.editTitle.id === t.dataset.id) endTitle(true); }
        else if (t.classList.contains('desc-in')) { if (ui.descEdit === t.dataset.id) endDesc(true); }
        else if (flushDrafts(document.activeElement)) render();
      }, 0);
    }
    // Keyboard only (a pointer is handled on click): an empty composer closes when focus leaves it.
    if (t.closest && (t.closest('.newrow') || t.closest('.cc'))) {
      setTimeout(() => {
        if (pointerDown || ui.pop) return;
        if (closeEmpty(document.activeElement)) render();
      }, 0);
    }
  });

  document.addEventListener('keydown', (e) => {
    const t = e.target;
    const mod = e.ctrlKey || e.metaKey;

    if (t.closest?.('.capture')) {
      if(e.key==='Escape'){e.preventDefault();if(!capture.creating){if(capture.card||capture.busy)cancelCapture();else t.blur();}return;}
      if(e.key==='Enter'&&!e.isComposing){
        if(t.id==='capture-text'){if(!e.shiftKey){e.preventDefault();analyzeCapture();}return;}
        if(capture.card&&!['BUTTON','SELECT'].includes(t.tagName)&&!e.shiftKey&&(!['description','checklist'].includes(t.dataset.capture)&&t.dataset.captureStep===undefined||mod)){e.preventDefault();createCapture();return;}
      }
      return;
    }
    if (e.key.toLowerCase()==='c'&&!mod&&!e.altKey&&!isText(t)&&!t.isContentEditable&&!ui.pop){if($('#capture-text')){e.preventDefault();focusFk('capture:text');return;}}
    if (drag && e.key === 'Escape') { cancelDrag(); return; }

    // Date field from the keyboard: Enter saves the typed date; other keys mark it as typed.
    if (t.dataset && t.dataset.act === 'due') {
      if (e.key === 'Enter' && ui.dueDraft) { e.preventDefault(); if (flushDrafts(null)) render(); return; }
      if (e.key !== 'Tab' && e.key !== 'Shift') dueKeyed = true;
    }

    // A non-native button ("Editar descripción"): Enter and Space activate it; Space does not scroll.
    if (t.getAttribute && t.getAttribute('role') === 'button' && t.dataset.act && (e.key === 'Enter' || e.key === ' ') && !mod && !e.altKey) {
      e.preventDefault();
      t.click();
      return;
    }
    // The touch sheet is modal: Tab and Shift+Tab stay inside it.
    if (e.key === 'Tab' && ui.pop && ui.pop.sheet) {
      const pop = $('.pop');
      const f = pop ? $$('button, input, select, textarea, [tabindex="0"]', pop).filter((x) => !x.disabled && x.getClientRects().length) : [];
      e.preventDefault();
      if (!f.length) { if (pop) pop.focus(); return; }
      const i = f.indexOf(document.activeElement);
      const j = i < 0 ? (e.shiftKey ? f.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + f.length) % f.length;
      f[j].focus();
      return;
    }

    // Title editing
    if (t.classList.contains('title-in')) {
      if (e.key === 'Enter') { e.preventDefault(); t.dataset.ending = '1'; endTitle(true); }
      else if (e.key === 'Escape') { e.preventDefault(); t.dataset.ending = '1'; endTitle(false); }
      return;
    }
    // Description editing
    if (t.classList.contains('desc-in')) {
      if (e.key === 'Enter' && mod) { e.preventDefault(); t.dataset.ending = '1'; endDesc(true); }
      else if (e.key === 'Escape') { e.preventDefault(); t.dataset.ending = '1'; endDesc(false); }
      return;
    }
    // Checklist items
    if (t.dataset && t.dataset.ck !== undefined) {
      if (e.key === 'Enter') { e.preventDefault(); commitCheck(t, true); return; }
      if (e.key === 'Backspace' && t.value === '') {
        e.preventDefault();
        const id = t.dataset.id, k = t.dataset.k;
        delete ui.ckDraft[`${id}:${k}`];
        let prevK = null;
        mutate(() => {
          const cl = locate(id).t.checklist, i = ckIndex(id, k);
          if (i < 0) return;
          prevK = i > 0 ? cl[i - 1]._k : null;
          cl.splice(i, 1);
        });
        // Focus goes to the item that sat before the removed one, found by key after the save.
        if (!(prevK && focusFk(`ck:${id}:${prevK}`))) focusFk(`cknew:${id}`);
        return;
      }
      if (e.key === 'Escape') { t.blur(); }
      return;
    }
    if (t.dataset && t.dataset.cknew) {
      if (e.key === 'Enter') {
        e.preventDefault();
        const v = t.value.trim();
        if (!v) return;
        const id = t.dataset.id;
        t.value = '';
        delete ui.ckNew[id];
        mutate(() => { locate(id).t.checklist.push({ text: v, done: false, _k: newCk() }); });
        focusFk(`cknew:${id}`);
      }
      return;
    }
    // Comment box: Ctrl/Cmd+Enter sends, Escape leaves it with its text kept.
    if (t.classList.contains('cmt-in')) {
      if (e.key === 'Enter' && mod) { e.preventDefault(); sendComment(t.dataset.id); }
      else if (e.key === 'Escape') { e.preventDefault(); t.blur(); }
      return;
    }
    // Group composer
    if (t.classList.contains('new-in')) {
      if (e.key === 'Enter') {
        e.preventDefault();
        const v = t.value.replace(/\s+/g, ' ').trim();
        if (!v) return;
        const k = addKey(t.dataset.ctx, t.dataset.key);
        if (ui.adding[k]) ui.adding[k].draft = '';
        const pl = keyPlace(ctxById(t.dataset.ctx), t.dataset.key);
        createTask(t.dataset.ctx, pl.topicId, pl.projectId, v);
        focusFk('new:' + k);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeGroupAdd(addKey(t.dataset.ctx, t.dataset.key));
      }
      return;
    }
    // Context composer
    if (t.classList.contains('cc-in')) {
      if (e.key === 'Enter') {
        e.preventDefault();
        const a = ui.ctxAdd[t.dataset.ctx];
        const v = t.value.replace(/\s+/g, ' ').trim();
        if (!a || !v) return;
        const c = ctxById(a.ctx);
        const pl = ctxPlace(c, a);
        // No project to give (nothing chosen and no inbox, or a topic with no project and no inbox):
        // Enter creates nothing and opens the required choice.
        if (pl.projectId == null) {
          const pick = !pl.topicId && c.group_by === 'topic' ? 'group' : 'project';
          const cc = t.closest('.cc');
          openPop('create', { ctx: a.ctx, pick, anchor: $('.chip.is-req', cc) || $('.chip', cc) });
          return;
        }
        a.draft = '';
        createTask(a.ctx, pl.topicId, pl.projectId, v);
        focusFk('ccnew:' + a.ctx);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeCtxAdd(t.dataset.ctx);
      }
      return;
    }
    // Search
    if (t.dataset && t.dataset.fk === 'search') {
      if (e.key === 'Escape') { e.preventDefault(); ui.search = ''; const wasOpen = ui.searchOpen; ui.searchOpen = false; render(); (wasOpen ? $('[data-act="search-open"]') : $('#q')).focus(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); const r = $('.row'); if (r) focusRow(r.dataset.id); }
      return;
    }
    // Popover
    if (ui.pop) {
      const p = ui.pop;
      if (e.key === 'Escape') { e.preventDefault(); if (p.rename) { p.rename = false; p.q = ''; renderPop(); $('.pk-in').focus(); } else if (p.kind === 'move' && p.sub) closeSub(); else closePop(); return; }
      if (p.kind === 'menu') {
        const items = $$('.menu button');
        const i = items.indexOf(document.activeElement);
        if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
        return;
      }
      const inPick = t.classList.contains('pk-in');
      // Mover: typing or an arrow opens the first place picker (Topic at work, Proyecto in personal).
      const firstSub = () => { const c = locate(p.id)?.c; return c && c.group_by === 'topic' ? 'topic' : 'project'; };
      if (p.rename && inPick && e.key === 'Enter') {
        e.preventDefault();
        const name = t.value.replace(/\s+/g, ' ').trim();
        const id = p.id;
        closePop(false);
        if (name) mutate(() => { const L = locate(id); const tp = L.c.topics.find((x) => x.id === L.t.topic_id); if (tp) tp.name = name; }, 'Topic renombrado');
        focusRow(id);
        return;
      }
      if (p.kind === 'move' && !inPick && /^[1-4]$/.test(e.key) && !mod) {
        e.preventDefault();
        const id = p.id; closePop(false); moveH(id, H[+e.key - 1]); focusRowNear(id);
        return;
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!inPick) { if (p.kind === 'move' && !p.sub) openSub(firstSub()); else { const inp = $('.pk-in'); if (inp) inp.focus(); } return; }
        const n = (p.items || []).length;
        if (n) { p.idx = (p.idx + (e.key === 'ArrowDown' ? 1 : -1) + n) % n; renderPop(); }
        return;
      }
      if (e.key === 'Enter' && inPick) { e.preventDefault(); choosePick(p.idx); return; }
      if (!inPick && e.key.length === 1 && e.key !== ' ' && !mod && !e.altKey) {
        if (p.kind === 'move' && !p.sub) { openSub(firstSub()); return; }
        const inp = $('.pk-in'); if (inp) inp.focus(); return;
      }
      return;
    }
    if (isText(t)) return;

    if (mod && (e.key === 'z' || e.key === 'Z') && !e.shiftKey) { e.preventDefault(); undo(); return; }
    if (e.key === '/' && !mod) { e.preventDefault(); ui.searchOpen = true; render(); focusFk('search'); return; }
    if ((e.key === 'p' || e.key === 'P') && !mod && !e.altKey && (propCount() || ui.queue)) { e.preventDefault(); toggleQueue(); return; }

    // Horizon tabs: arrows move between tabs.
    if (t.getAttribute && t.getAttribute('role') === 'tab' && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
      e.preventDefault();
      const i = H.indexOf(t.dataset.h) + (e.key === 'ArrowRight' ? 1 : -1);
      const h = H[(i + H.length) % H.length];
      setHorizon(h);
      $(`.tabs [data-h="${h}"]`).focus();
      return;
    }

    const row = t.classList && t.classList.contains('row') ? t : null;
    if (!row) {
      if (e.key === 'Escape' && t.closest && t.closest('.cc')) { e.preventDefault(); closeCtxAdd(t.closest('.cc').dataset.ctx); return; }
      if (e.key === 'Escape' && t.closest && t.closest('.blk')) { const id = t.closest('.blk').dataset.block; ui.open = null; render(); focusRow(id); }
      return;
    }
    const id = row.dataset.id;
    const rows = $$('.row');
    const idx = rows.indexOf(row);
    if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) { e.preventDefault(); reorder(id, e.key === 'ArrowUp' ? -1 : 1); focusRow(id); return; }
    switch (e.key) {
      case 'ArrowDown': e.preventDefault(); if (rows[idx + 1]) focusRow(rows[idx + 1].dataset.id); return;
      case 'ArrowUp': e.preventDefault(); if (rows[idx - 1]) focusRow(rows[idx - 1].dataset.id); return;
      case ' ': e.preventDefault(); toggleDone(id); return;
      case 'Enter': e.preventDefault(); toggleOpen(id); return;
      case 'Escape': if (ui.open && ui.open.id === id) { e.preventDefault(); toggleOpen(id); } return;
      case 'e': case 'E': e.preventDefault(); startTitle(id); return;
      case 'm': case 'M': e.preventDefault(); openPop('move', { id, anchor: $('.mv', row) }); return;
      case 'n': case 'N': e.preventDefault(); if (e.shiftKey) openCtxAdd(row.dataset.ctx); else startAdd(row.dataset.ctx, row.dataset.key); return;
      // A applies, D dismisses the row's open proposal; with nothing open the keys do nothing.
      case 'a': case 'A': if (locate(id)?.t.proposal && !mod) { e.preventDefault(); answer(id, 'apply', true); } return;
      case 'd': case 'D': if (locate(id)?.t.proposal && !mod) { e.preventDefault(); answer(id, 'dismiss', true); } return;
      default: break;
    }
  });

  /* ---------- drag (pointer: mouse or pen; touch uses the sheet) ---------- */
  let drag = null;
  document.addEventListener('pointerdown', (e) => {
    const hd = e.target.closest('[data-drag]');
    if (!hd || e.button !== 0 || e.pointerType === 'touch') return;
    drag = { id: hd.dataset.drag, x: e.clientX, y: e.clientY, on: false, moved: false, ghost: null, target: null };
  });
  document.addEventListener('pointermove', (e) => {
    if (!drag) return;
    if (!drag.on) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
      const L = locate(drag.id);
      if (!L) { drag = null; return; }
      drag.on = true; drag.moved = true;
      drag.L = L;
      const g = document.createElement('div');
      g.className = 'ghost';
      g.textContent = L.t.title;
      document.body.appendChild(g);
      drag.ghost = g;
      const src = document.querySelector(`.row[data-id="${CSS.escape(drag.id)}"]`);
      if (src) src.classList.add('is-dragging');
      document.body.style.cursor = 'grabbing';
    }
    e.preventDefault();
    drag.ghost.style.left = Math.min(e.clientX + 12, document.documentElement.clientWidth - drag.ghost.offsetWidth - 4) + 'px';
    drag.ghost.style.top = e.clientY + 8 + 'px';
    findTarget(e.clientX, e.clientY);
  });
  document.addEventListener('pointerup', () => {
    if (!drag) return;
    const d = drag;
    if (!d.on) { drag = null; return; }
    cleanupDrag();
    setTimeout(() => { drag = null; }, 0);
    const tg = d.target;
    if (!tg) return;
    if (tg.type === 'h') moveH(d.id, tg.h);
    else if (tg.type === 'group') setGroup(d.id, tg.key);
    else if (tg.type === 'row') placeAt(d.id, tg.id, tg.after);
  });
  function cleanupDrag() {
    if (!drag) return;
    if (drag.ghost) drag.ghost.remove();
    $$('.is-drop').forEach((x) => x.classList.remove('is-drop'));
    $$('.is-dragging').forEach((x) => x.classList.remove('is-dragging'));
    document.body.style.cursor = '';
  }
  function cancelDrag() { cleanupDrag(); drag = null; }
  function findTarget(x, y) {
    $$('.is-drop').forEach((n) => n.classList.remove('is-drop'));
    drag.target = null;
    const el = document.elementFromPoint(x, y);
    if (!el) return;
    const L = drag.L;
    const tab = el.closest('[data-drop-h]');
    if (tab) {
      if (tab.dataset.dropH !== L.h) { tab.classList.add('is-drop'); drag.target = { type: 'h', h: tab.dataset.dropH }; }
      return;
    }
    const gh = el.closest('[data-drop-group]');
    if (gh) {
      if (gh.dataset.ctx === L.c.id && gh.dataset.dropGroup !== gkey(L.c, L.t)) { gh.classList.add('is-drop'); drag.target = { type: 'group', key: gh.dataset.dropGroup }; }
      return;
    }
    // Between rows only where the backend keeps an order (Hoy, Semana). In Próxima and Después a drag
    // offers group headers and horizon tabs only.
    const row = el.closest('.row');
    if (row && !row.closest('.starred-section') && keepsOrder(L.h) && row.dataset.id !== drag.id && row.dataset.ctx === L.c.id) {
      const r = row.getBoundingClientRect();
      row.classList.add('is-drop');
      drag.target = { type: 'row', id: row.dataset.id, after: y > r.top + r.height / 2 };
    }
  }

  window.addEventListener('resize', () => { if (ui.pop && !ui.pop.sheet) renderPop(); });

  const nativeHost = window.OutlineHost;
  const showStarred = nativeHost?.features?.starredSection === true;
  const origins = new Map([['own', '']]);
  const transport = nativeHost || {
    async request(id, {method = 'GET', path, headers = {}, body}) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), path === '/api/v1/outline/capture' ? 9000 : /\/tasks\/[^/]+\/thread$/.test(path) ? 37000 : 12000);
      try {
        const response = await fetch((origins.get(id) || '') + path, {
          method, headers: {'Content-Type':'application/json', ...headers},
          body: body === undefined ? undefined : JSON.stringify(body),
          credentials: 'include', signal: controller.signal,
        });
        return {status:response.status, headers:Object.fromEntries(response.headers),
          json:response.status === 304 ? null : await response.json().catch(() => null)};
      } finally { clearTimeout(timeout); }
    },
  };
  const records = new Map(), aliases = new Map(), detailsLoading = new Set();
  let queued = Promise.resolve(), pendingWrites = 0, retryWrite = null;
  const revisions = new Map(), failedDrafts = new Map();
  const uid = () => crypto.randomUUID();
  const realId = id => aliases.get(id) || id;
  const rowId = (cid, id) => cid + '::' + id;
  function normalize(cid, snapshot, previous) {
    const retainLater = previous?.later_loaded && previous.later_version === snapshot.later?.version;
    const c = {...snapshot, id:cid, group_by:snapshot.topics?.length ? 'topic' : 'project',
      topics:uniqueIds(snapshot.topics||[]),projects:uniqueIds(snapshot.projects||[]),
      horizons:{...snapshot.horizons, later:retainLater ? previous.horizons.later : [], unplaced:[]},
      starred_available:Array.isArray(snapshot.starred),
      later_total:snapshot.later?.count || 0, later_loaded:retainLater || false,
      later_open_total:snapshot.later?.open_count, later_starred_total:snapshot.later?.starred_open_count || 0, later_version:snapshot.later?.version,
      week_group_order:[], later_extra:0};
    if (showStarred && c.starred_available) {
      const stars = new Map(snapshot.starred.map(t => [t.server_id || t.id, t]));
      const seen = new Set();
      for (const h of TASK_BUCKETS) {
        c.horizons[h] = (c.horizons[h] || []).flatMap(t => {
          const id = t.server_id || t.id;
          const star = stars.get(id);
          if (seen.has(id) || (star && (star.horizon || 'unplaced') !== h)) return [];
          if (!star && h === 'later' && t.starred) return [];
          seen.add(id);
          return [star || t];
        });
      }
      for (const [id, t] of stars) {
        if (!seen.has(id)) c.horizons[H.includes(t.horizon) ? t.horizon : 'unplaced'].push(t);
      }
    }
    for (const h of TASK_BUCKETS) c.horizons[h] = (c.horizons[h] || []).map(t => {
      const old = previous && TASK_BUCKETS.flatMap(h => previous.horizons[h]).find(x => x.server_id === (t.server_id || t.id));
      return {...t, server_id:t.server_id || t.id, id:rowId(cid,t.server_id || t.id),
        body:t.body ?? old?.body ?? null, details_loaded:old?.details_loaded && old.revision===t.revision,
        checklist:(t.checklist || []).map((x,i) => ({...x, _k:old?.checklist.filter(y=>y.text.trim())[i]?._k || newCk()})).concat((old?.checklist || []).filter(x=>!x.text.trim()))};
    });
    c.week_group_order = [...new Set(c.horizons.week.map(t => t.topic_id ? 'topic:'+t.topic_id : 'project:'+t.project_id))];
    c.later_extra = c.later_loaded ? Math.max(0,c.later_total-c.horizons.later.length) : 0;
    return c;
  }
  function accessLine(c) {
    const rec = records.get(c.id);
    if (rec?.error) return `<div class="access-line">No responde · <button data-retry="${esc(c.id)}">Reintentar</button></div>`;
    if (c.can_write) return '';
    return `<div class="access-line"><a href="${esc((origins.get(c.id)||'')+'/login')}"${c.id !== 'own' ? ' target="_blank" rel="noopener"' : ''}>Inicia sesión para editar</a></div>`;
  }
  const writable = c => c?.can_write && !records.get(c.id)?.error;
  function applyAccess() {
    // Sections of the list, and the queue's items (the queue mixes both contexts).
    for (const section of $$('.ctx, .q-it, .starred-context')) {
      const c = ctxById(section.dataset.ctx);
      if (writable(c)) continue;
      for (const el of $$('input,textarea,select,.gh-add,.band-add,[data-act="ctx-add"],[data-act="star"],[data-act="focus"],[data-act="pick-topic"],[data-act="pick-project"],[data-act="desc-edit"],[data-act="move"],[data-act^="prop-"],[data-act^="comment-"]',section)) {
        el.disabled = true;
        el.setAttribute('aria-disabled','true');
      }
      for (const el of $$('[data-act="edit-title"], [data-act="desc-edit"]',section)) {
        el.setAttribute('aria-disabled','true');
        el.tabIndex = -1;
      }
    }
  }
  document.addEventListener('keydown', e => {
    const el=e.target.closest('[data-ctx]');
    if(e.target.closest('[data-act="act-toggle"]')) return;
    if(el && !writable(ctxById(el.dataset.ctx)) && [' ','e','E','n','N','m','M','ArrowUp','ArrowDown'].includes(e.key)) { e.preventDefault();e.stopImmediatePropagation(); }
  },true);
  document.addEventListener('click', e => {
    const retry = e.target.closest('[data-retry]');
    if (retry) { refreshContext(retry.dataset.retry, true); return; }
    if (e.target.closest('[data-retry-write]')) { const fn = retryWrite; retryWrite=null; fn?.(); return; }
    const copy = e.target.closest('[data-copy-thread],[data-copy-thread-url]');
    if (copy) {
      const url = copy.dataset.copyThreadUrl;
      try { Promise.resolve(navigator.clipboard.writeText(url || copy.dataset.copyThread))
        .catch(() => toast(url ? 'No se pudo copiar el enlace' : 'No se pudo copiar el id')); }
      catch { toast(url ? 'No se pudo copiar el enlace' : 'No se pudo copiar el id'); }
      return;
    }
    const el = e.target.closest('[data-act]');
    const reads = ['band','hide','show','group','done-list','focus-open','search-open','menu','undo','desc-more','queue','queue-new','act-more','act-toggle','comment-del-no'];
    if (!el || reads.includes(el.dataset.act)) return;
    const c = ctxById(el.dataset.ctx) || locate(el.dataset.id || el.closest('[data-id]')?.dataset.id)?.c;
    if (c && !writable(c)) { e.preventDefault();e.stopImmediatePropagation();toast('Inicia sesión para editar'); }
  },true);
  let threadAsk = null;
  const threadPending = new Set(), threadLoading = new Set(), threadChoices = new Map(), createdThreads = new Map();
  const threadPrefKey = L => JSON.stringify([L.c.id, L.t.project_id]);
  function threadLine(c, t) {
    const records = new Map();
    const existing = t.detail_links || (t.links?.primary ? [{thread_id:t.links.primary,url:t.links.primary_url,desktop_url:t.links.primary_desktop_url}] : []);
    for (const link of [...existing, ...(createdThreads.get(t.id) || [])]) {
      if (!records.has(link.thread_id) || link.url) records.set(link.thread_id, link);
    }
    const links = [...records.values()].map(link => {
      const desktop = typeof link.desktop_url === 'string'
        && /^t3code:\/\/threads\/[A-Za-z0-9._~%-]+\/[A-Za-z0-9._~%-]+$/.test(link.desktop_url);
      if (link.url) {
        const target = desktop ? '' : ' target="_blank" rel="noopener"';
        return `<a class="lnk" href="${esc(desktop ? link.desktop_url : link.url)}"${target}>${esc(link.url)}</a> · <button data-copy-thread-url="${esc(link.url)}">Copiar enlace</button>`;
      }
      return `<span>Thread ${esc(link.thread_id)}</span> · <button data-copy-thread="${esc(link.thread_id)}">Copiar id</button>`;
    }).join(' · ');
    if (!writable(c) || !c.thread_launch) return links;
    const id = esc(t.id), pending = threadPending.has(t.id), loading = threadLoading.has(t.id);
    const choice = threadChoices.get(t.id);
    const control = threadAsk === t.id && !pending
      ? `<span>¿Crear thread${choice ? ' en ' + esc(choice.name) : ''}? <button type="button" class="lnk" data-act="thread-yes" data-id="${id}" data-fk="thread-yes:${id}">Sí</button> <button type="button" class="lnk" data-act="thread-no" data-id="${id}" data-fk="thread-no:${id}">No</button></span>`
      : `<button type="button" class="lnk" data-act="thread-new" data-id="${id}" data-fk="thread:${id}"${pending || loading ? ' disabled aria-busy="true"' : ''}>${pending ? 'Creando…' : loading ? 'Cargando…' : 'Nuevo thread en T3'}</button>`;
    return links + (links ? ' · ' : '') + control;
  }
  async function askThread(id, anchor) {
    const L = locate(id);
    if (!L || !writable(L.c) || threadPending.has(id) || threadLoading.has(id)) return;
    threadChoices.delete(id);
    if (L.c.projects?.some(p => p.id === L.t.project_id && p.repo_path)) {
      threadAsk = id; render(); focusFk('thread-no:' + id); return;
    }
    threadLoading.add(id); render();
    try {
      const r = await transport.request(L.c.id, {path: `/api/v1/tasks/${encodeURIComponent(L.t.server_id)}/thread/projects`, method: 'GET'});
      if (r.status !== 200) {
        toast(typeof r.json?.detail === 'string' ? r.json.detail : 'No se pudieron cargar los proyectos de T3.'); return;
      }
      if (!r.json?.projects?.length) { toast('T3 no tiene proyectos disponibles aquí.'); return; }
      const last = prefs.threadProjects[threadPrefKey(L)];
      const projects = r.json.projects.map(x => ({key: x.id, name: x.title, path: x.path, current: x.id === last}));
      projects.sort((a, b) => Number(b.current) - Number(a.current));
      openPop('thread', {id, projects, anchor});
    } catch { toast('No se pudieron cargar los proyectos de T3.'); }
    finally { threadLoading.delete(id); render(); }
  }
  async function createThread(id) {
    const L = locate(id);
    if (!L || !writable(L.c) || threadPending.has(id)) return;
    const choice = threadChoices.get(id);
    threadAsk = null; threadPending.add(id); render();
    try {
      const r = await write(L.c.id, `/api/v1/tasks/${encodeURIComponent(L.t.server_id)}/thread`, choice ? {project: choice.key} : undefined);
      if (r.status !== 201) {
        toast(typeof r.json?.detail === 'string' ? r.json.detail : 'T3 no pudo crear el thread.');
        return;
      }
      if (choice) { prefs.threadProjects[threadPrefKey(L)] = choice.key; savePrefs(); }
      createdThreads.set(id, [...(createdThreads.get(id) || []), {thread_id:r.json.thread_id,url:r.json.url,desktop_url:r.json.desktop_url}]);
      const current = locate(id);
      if (current) current.t.details_loaded = false;
      toast('Thread creado en T3' + (r.json.linked ? '' : ' · sin vincular') + (r.json.model
        ? ' · modelo ' + r.json.model.model + (r.json.model.source === 'project_history'
          ? ' (el último de esa carpeta)' : ' (de reserva)') : ''));
    } catch {
      toast('T3 no pudo crear el thread.');
    } finally {
      threadChoices.delete(id); threadPending.delete(id); render(); focusFk('thread:' + id);
    }
  }
  async function refreshContext(cid, force=false) {
    const rec = records.get(cid) || {}; records.set(cid,rec);
    try {
      const r = await transport.request(cid,{method:'GET',path:showStarred ? '/api/v1/outline?include_starred=true&calendar=true' : '/api/v1/outline',headers:!force && rec.etag ? {'If-None-Match':rec.etag} : {}});
      if (r.status === 304) {rec.error=false; refreshOpenActivity(cid); if(!pendingWrites)render(); return;}
      if (r.status !== 200) throw Object.assign(new Error('snapshot'),{status:r.status});
      const prior = ctxById(cid);
      const c = normalize(cid,r.json,prior);
      for (const h of TASK_BUCKETS) for (const t of c.horizons[h]) revisions.set(t.id,t.revision);
      if (pendingWrites > 1) { rec.etag = null; return; }
      if (rec.loaded && prior) noteProposalChanges(prior, c);
      rec.loaded = true;
      const index = data.contexts.findIndex(x => x.id === cid);
      if (index < 0) data.contexts.push(c); else data.contexts[index]=c;
      rec.etag = r.headers?.get?.('etag') || r.headers?.etag;
      rec.error=false;
      const {batches_open, ...cachedSnapshot}=r.json;
      store.set('outline.snapshot.'+cid,JSON.stringify(cachedSnapshot));
      if (!nativeHost && cid==='own' && r.json.peer?.url && !origins.has('peer')) {
        const url = new URL(r.json.peer.url);
        if (!['https:','http:'].includes(url.protocol)) throw new Error('peer URL');
        origins.set('peer',url.origin);
        addCached({id:'peer',label:r.json.peer.label});
        refreshContext('peer');
      }
      if (prior?.later_loaded && (force || ui.queue || prefs.h === 'later')) c.later_loaded=false;
      if (prefs.h==='later' || ui.queue || ui.search.trim()) loadLater(cid);
      refreshOpenActivity(cid);
    } catch(e) {rec.error=true; if (e.status===401 && ctxById(cid)) ctxById(cid).can_write=false;}
    if (!pendingWrites) render();
  }
  function addCached(ctx) {
    let cached=null;try {cached=JSON.parse(store.get('outline.snapshot.'+ctx.id));}catch{}
    const c=normalize(ctx.id,cached || {label:ctx.label,can_write:false,horizons:{},topics:[],projects:[]});
    c.can_write=false;data.contexts.push(c);
  }
  async function loadLater(cid) {
    const rec=records.get(cid),c=ctxById(cid);
    if (!rec || !c || c.later_loaded || rec.loadingLater) return;
    rec.loadingLater=true;
    try {
      const rows=[],seen=new Set();let cursor=0;
      const version=c.later_version;
      do {
        const r=await transport.request(cid,{method:'GET',path:'/api/v1/outline/later?limit=100&cursor='+cursor+(showStarred ? '&calendar=true' : '')+(version ? '&version='+encodeURIComponent(version) : '')});
        if(r.status!==200) throw Error('later');
        if(version && r.json.version!==version)throw Error('later changed');
        if(r.json.cursor!==null && (!Number.isInteger(r.json.cursor) || r.json.cursor<=cursor || !r.json.rows.length))throw Error('later cursor');
        for(const row of r.json.rows){if(seen.has(row.id))throw Error('later duplicate');seen.add(row.id);rows.push(row);}
        cursor=r.json.cursor;
      } while(cursor!==null);
      const before = { horizons: { later: c.horizons.later, today: [], week: [], next: [], unplaced: [] } };
      if (ctxById(cid) !== c) return;
      const currentStars = new Map(c.horizons.later.filter(t => t.starred).map(t => [t.server_id, t]));
      c.horizons.later=rows.map(t => {
        const current = currentStars.get(t.id);
        currentStars.delete(t.id);
        return current && current.revision >= t.revision ? current : {...t,server_id:t.id,id:rowId(cid,t.id),body:null,checklist:(t.checklist||[]).map(x=>({...x,_k:newCk()}))};
      }).concat(showStarred ? [...currentStars.values()] : []);
      noteProposalChanges(before, c);
      c.later_loaded=true;c.later_extra=Math.max(0,c.later_total-c.horizons.later.length);
    } catch {rec.error=true;} finally {
      rec.loadingLater=false;
      if (ctxById(cid) !== c && (prefs.h === 'later' || ui.queue || ui.search.trim())) loadLater(cid);
      if(!pendingWrites)render();
    }
  }
  /* Batches belong to a dashboard, so every key and request includes its context. */
  const batches={open:false, lists:new Map(), states:new Map(), link:null};
  const batchContexts=()=>visibleCtxs().filter(c=>writable(c)&&Number.isInteger(c.batches_open));
  const batchCount=()=>batchContexts().reduce((n,c)=>n+Math.max(0,c.batches_open),0);
  const batchKey=(cid,id)=>cid+':'+id;
  const batchState=el=>batches.states.get(el.dataset.key);
  const batchHorizon=item=>item.task.horizon||'next';
  function batchView(){
    const cs=batchContexts(), rows=[];
    const notices=cs.map(c=>{
      const l=batches.lists.get(c.id);
      if(l?.busy)return '<p class="empty" aria-busy="true">Cargando…</p>';
      if(l?.error)return `<p class="access-line">No se pudieron cargar los lotes de ${esc(c.label)}. <button type="button" class="lnk" data-act="batch-retry" data-ctx="${esc(c.id)}">Reintentar</button></p>`;
      for(const b of l?.rows||[])rows.push({c,b});
      return '';
    }).join('');
    rows.sort((a,b)=>b.b.created_at-a.b.created_at);
    return `<main class="list is-queue" aria-label="Lotes abiertos">${notices}${rows.map(({c,b})=>batchCard(c,b)).join('')}${!rows.length&&!notices?'<p class="empty">No hay lotes abiertos.</p>':''}</main>`;
  }
  function batchCard(c,b){
    const key=batchKey(c.id,b.id),s=batches.states.get(key),n=s.checked.size;
    const attrs=`data-key="${esc(key)}"`;
    const locked=s.busy||s.submission;
    const items=b.items.map(i=>{
      const t=i.task,problem=s.errors.get(i.index),expanded=s.expanded.has(i.index);
      const editable=s.revision&&Array.isArray(i.allowed_horizons);
      const horizon=s.horizons.get(i.index)||batchHorizon(i);
      const meta=[t.project_id?(c.projects.find(p=>p.id===t.project_id)?.name||'Proyecto desconocido'):'',t.topic_id?(c.topics.find(p=>p.id===t.topic_id)?.name||'Topic desconocido'):'',t.due_date?fmtDate(t.due_date).short:'',editable?'':HL[horizon]];
      const choices=editable?`<label class="batch-horizon"><span class="flab">Horizonte</span><select class="fbtn" ${attrs} data-batch-horizon data-index="${i.index}" data-fk="horizon:${esc(key)}:${i.index}" aria-label="Horizonte de ${esc(t.title)}"${locked||!i.allowed_horizons.length?' disabled':''}>${H.map(h=>`<option value="${h}"${h===horizon?' selected':''}${i.allowed_horizons.includes(h)?'':' disabled'}>${HL[h]}</option>`).join('')}</select></label>`:'';
      return `<li class="ev"><label class="ckr"><input type="checkbox" ${attrs} data-batch-check data-index="${i.index}" data-fk="${esc(key)}:${i.index}"${s.checked.has(i.index)?' checked':''}${problem||locked?' disabled':''}><span class="pps-r">${esc(t.title)}</span></label><div class="pps-h">${meta.filter(Boolean).map(esc).join(' · ')}${t.starred?` <span aria-label="Con estrella">${ICON.star}</span>`:''}</div>${choices}${problem?`<p class="hint" role="status">! ${esc(problem)}</p>`:''}<button type="button" class="lnk" data-act="batch-detail" ${attrs} data-index="${i.index}" data-fk="detail:${esc(key)}:${i.index}" aria-expanded="${expanded}">${expanded?'Ocultar detalle':'Ver detalle'}</button>${expanded?`<p class="ev-b">${esc(t.description||'Sin descripción')}</p><ol class="checks">${(t.checklist||[]).map(text=>`<li class="pps-r">${esc(text)}</li>`).join('')}</ol>`:''}</li>`;
    }).join('');
    return `<section class="pps" data-batch="${esc(b.id)}" data-ctx="${esc(c.id)}" tabindex="-1" data-fk="card:${esc(key)}" role="region" aria-label="${esc(b.title)}" aria-busy="${!!s.busy}"><h2 class="pps-r">${esc(b.title)}</h2><div class="pps-h">${esc(b.author)}${b.origin?.on_behalf_of?' · en nombre de '+esc(b.origin.on_behalf_of):''} · ${esc(c.label)} · ${esc(ago(b.created_at,true))}</div>${b.note?`<p class="pps-r">${esc(b.note)}</p>`:''}<ul class="tl">${items}</ul>${s.error?`<p class="hint" role="status">${esc(s.error)}</p>`:''}<div class="pps-a"><button type="button" class="fbtn" data-act="batch-apply" ${attrs} data-fk="apply:${esc(key)}"${!n&&!s.submission||s.busy?' disabled':''}>${s.submission&&!s.busy?'Reintentar creación':`Crear ${n} tareas`}</button>${s.ask?`<span>¿Descartar el lote? <button type="button" class="lnk" data-act="batch-yes" ${attrs}${locked?' disabled':''}>Sí</button> <button type="button" class="lnk" data-act="batch-no" ${attrs} data-fk="batch-no:${esc(key)}"${locked?' disabled':''}>No</button></span>`:`<button type="button" class="fbtn" data-act="batch-dismiss" ${attrs}${locked?' disabled':''}>Descartar</button>`}</div></section>`;
  }
  document.addEventListener('change',e=>{
    const el=e.target;
    if(!el.matches('[data-batch-check],[data-batch-horizon]'))return;
    const s=batchState(el),i=+el.dataset.index;
    if(s.busy||s.submission)return;
    if(el.matches('[data-batch-horizon]')){
      const item=s.items.find(item=>item.index===i);
      if(!item?.allowed_horizons?.includes(el.value))return;
      if(el.value===batchHorizon(item))s.horizons.delete(i);else s.horizons.set(i,el.value);
      if(s.errors.delete(i))s.checked.add(i);
      render();
    }else if(!s.errors.has(i)){
      el.checked?s.checked.add(i):s.checked.delete(i);
      render();
    }
  });
  async function loadBatches(cid){
    await Promise.all(batchContexts().filter(c=>(!cid||c.id===cid)&&c.batches_open>0).map(async c=>{
      if(batches.lists.get(c.id)?.busy)return;
      const l={busy:true,rows:[]};batches.lists.set(c.id,l);render();
      try{
        const r=await transport.request(c.id,{method:'GET',path:'/api/v1/task-batches?state=open'});
        if(r.status!==200)throw Error('list');
        l.rows=r.json.batches;
        for(const b of l.rows){
          const key=batchKey(c.id,b.id),old=batches.states.get(key);
          const s=old&&old.revision===b.revision?old:{revision:b.revision,checked:new Set(b.items.map(i=>i.index)),expanded:new Set(),horizons:new Map()};
          s.items=b.items;
          s.errors=new Map();
          for(const item of b.items){
            const picked=s.horizons.get(item.index);
            const problem=picked?(item.allowed_horizons?.includes(picked)?null:'El horizonte elegido ya no está disponible.'):item.problems[0];
            if(problem)s.errors.set(item.index,problem);
          }
          for(const i of s.errors.keys())s.checked.delete(i);
          batches.states.set(key,s);
        }
      }catch{l.error=true;}finally{l.busy=false;render();}
    }));
    if(batches.link){
      const id=batches.link;batches.link=null;
      const card=$$('[data-batch]').find(e=>e.dataset.batch===id);
      if(card)card.focus();else toast('Ese lote ya no está abierto.');
    }
  }
  async function resolveBatch(el,verb){
    const key=el.dataset.key,s=batches.states.get(key),card=el.closest('[data-batch]'),cid=card.dataset.ctx,id=card.dataset.batch;
    if(s.busy||!writable(ctxById(cid))||(verb==='dismiss'&&s.submission))return;
    if(verb==='apply'&&!s.submission){
      const indexes=[...s.checked].sort((a,b)=>a-b);
      if(!indexes.length)return;
      const horizons=Object.fromEntries(indexes.filter(i=>s.horizons.has(i)).map(i=>[i,s.horizons.get(i)]));
      s.submission={indexes,...(s.revision?{revision:s.revision}:{}),...(Object.keys(horizons).length?{horizons}:{})};
    }
    s.busy=true;s.error='';render();
    try{
      const r=await transport.request(cid,{method:'POST',path:`/api/v1/task-batches/${encodeURIComponent(id)}/${verb}`,headers:{'X-Hermes-CSRF':'1'},...(verb==='apply'?{body:s.submission}:{})});
      if(r.status>=400&&r.status<500)s.submission=null;
      if(r.status===409){toast(typeof r.json?.detail==='string'?r.json.detail:'Ese lote ya se resolvió.');await loadBatches(cid);return;}
      if(r.status===422&&r.json?.errors){for(const e of r.json.errors){s.errors.set(e.index,e.detail);s.checked.delete(e.index);}return;}
      if(verb==='apply'&&r.status===200&&r.json?.failed){
        s.error=`Se crearon ${r.json.created.length} de ${s.submission.indexes.length} tareas. ${r.json.failed.detail} Reintenta la creación.`;
        return;
      }
      if(r.status!==(verb==='apply'?201:200))throw Error('resolve');
      const l=batches.lists.get(cid);l.rows=l.rows.filter(b=>b.id!==id);
      ctxById(cid).batches_open=Math.max(0,ctxById(cid).batches_open-1);
      toast(verb==='apply'?`${r.json.created.length} tareas creadas en ${ctxById(cid).label}`:'Lote descartado');
      render();
      await refreshContext(cid,true);
    }catch{s.error='No se pudo crear el lote. Reintenta.';}finally{s.busy=false;render();}
  }
  function batchLink(){
    const match=/^#lote=([^&]+)$/.exec(location.hash);
    if(!match||!batchContexts().length)return;
    batches.link=decodeURIComponent(match[1]);batches.open=true;leaveQueue();render();loadBatches();
  }
  window.addEventListener('hashchange',batchLink);

  /* ---------- proposals and comments: transport ---------- */
  const fullProps = new Map();     // proposal id -> details loaded with the open task's activity
  const answering = new Set();     // proposal ids with an apply or dismiss in flight
  const propOf = (t) => (t && t.proposal ? { ...(fullProps.get(t.proposal.id) || {}), ...t.proposal } : null);
  function propCount() {
    return visibleCtxs().reduce((n, c) => n + (Number.isFinite(c.proposals_open) ? c.proposals_open : H.reduce((m, h) => m + c.horizons[h].filter((t) => t.proposal).length, 0)), 0);
  }
  const write = (cid, path, body, method = 'POST') => transport.request(cid, { method, path, body, headers: { 'X-Hermes-CSRF': '1', 'Idempotency-Key': uid() } });
  /* Compare the rows on screen with a fresh snapshot: a replaced proposal is marked "Cambió"; one closed
   * elsewhere leaves a quiet line in place instead of vanishing under the pointer. */
  function noteProposalChanges(prior, next) {
    const before = new Map(TASK_BUCKETS.flatMap((h) => prior.horizons[h]).map((t) => [t.id, t]));
    for (const h of TASK_BUCKETS) for (const t of next.horizons[h]) {
      const o = before.get(t.id);
      if (!o) continue;
      const a = o.proposal, b = t.proposal;
      if (a && b && a.id !== b.id) { ui.changed.add(t.id); if (ui.settled[t.id]) delete ui.settled[t.id]; }
      else if (!a && b && ui.settled[t.id]) { delete ui.settled[t.id]; ui.changed.add(t.id); }
      else if (a && !b && !ui.settled[t.id] && !answering.has(a.id)) {
        ui.settled[t.id] = { verb: t.status === a.status ? 'elsewhere-applied' : 'elsewhere', p: { ...a, ...(fullProps.get(a.id) || {}) }, status: t.status, wasOpen: !isClosed(o) };
        ui.changed.delete(t.id);
      }
    }
  }
  /* Apply or dismiss. The row stays where it is and its line turns into "Aplicada · Deshacer". */
  function answer(id, verb, fromKeys = false) {
    const L = locate(id);
    if (!L || !L.t.proposal) return;
    if (!writable(L.c)) { toast('Inicia sesión para editar'); return; }
    flushDrafts(null);
    const p = propOf(L.t), prevStatus = L.t.status, cid = L.c.id;
    ui.settled[id] = { verb: verb === 'apply' ? 'applied' : 'dismissed', p, prevStatus, wasOpen: !isClosed(L.t) };
    ui.changed.delete(id);
    if (verb === 'apply') L.t.status = p.status;
    L.t.proposal = null;
    if (Number.isFinite(L.c.proposals_open)) L.c.proposals_open = Math.max(0, L.c.proposals_open - 1);
    history.push({ kind: 'proposal', taskId: id });
    answering.add(p.id);
    // From the keyboard in the queue, focus goes on to the next open proposal; in the list it stays.
    const next = fromKeys && ui.queue ? $$('.row').map((r) => r.dataset.id).slice($$('.row').findIndex((r) => r.dataset.id === id) + 1).find((x) => locate(x)?.t.proposal) : null;
    render();
    focusRow(next || id);
    toast(verb === 'apply' ? `Aplicada: ${statusLabel(p.status)}` : 'Propuesta descartada', true);
    pendingWrites++;
    queued = queued.then(async () => {
      try {
        const r = await write(cid, `/api/v1/proposals/${encodeURIComponent(p.id)}/${verb}`, {});
        if (r.status === 409) {
          // Replaced or closed before the click reached the server: nothing changed; show what is there now.
          ui.settled[id] = { verb: 'conflict', p, wasOpen: ui.settled[id]?.wasOpen };
          popAnswer(id);
          toast('La propuesta cambió antes de responderla. Revisa la nueva.');
        } else if (r.status === 401 || r.status === 403) {
          delete ui.settled[id]; popAnswer(id);
          if (r.status === 401 && ctxById(cid)) ctxById(cid).can_write = false;
          toast('Inicia sesión para editar');
        } else if (r.status < 200 || r.status >= 300) {
          delete ui.settled[id]; popAnswer(id); toast('No se guardó el cambio.');
        }
      } catch (e) { delete ui.settled[id]; popAnswer(id); toast('Sin conexión. No se respondió la propuesta.'); }
      finally {
        pendingWrites--;
        await refreshContext(cid, true);
        answering.delete(p.id);
        if (ui.settled[id]?.verb === 'conflict' && locate(id)?.t.proposal) { delete ui.settled[id]; ui.changed.add(id); render(); }
      }
    });
  }
  function popAnswer(id) {
    for (let i = history.length - 1; i >= 0; i--) if (history[i].kind === 'proposal' && history[i].taskId === id) { history.splice(i, 1); break; }
  }
  /* Undo: after an apply, the old status goes back first (through the normal status write) and the
   * proposal reopens after, so the status write cannot close it as superseded. After a dismiss, reopen. */
  function undoAnswer(id) {
    const s = ui.settled[id];
    const L = locate(id);
    if (!s || !L || (s.verb !== 'applied' && s.verb !== 'dismissed')) return;
    if (!writable(L.c)) { toast('Inicia sesión para editar'); return; }
    if (L.t.proposal) { toast('Hay una propuesta nueva en esta tarea. No se deshizo.'); return; }
    const cid = L.c.id, p = s.p;
    popAnswer(id);
    delete ui.settled[id];
    if (s.verb === 'applied') L.t.status = s.prevStatus;
    L.t.proposal = { id: p.id, status: p.status, reason: p.reason, author: p.author, on_behalf_of: p.on_behalf_of || p.origin?.on_behalf_of || null, created_at: p.created_at };
    if (Number.isFinite(L.c.proposals_open)) L.c.proposals_open += 1;
    render();
    focusRow(id);
    toast('Propuesta abierta de nuevo');
    pendingWrites++;
    queued = queued.then(async () => {
      try {
        // A newer proposal may have arrived since the last snapshot. Check before restoring status,
        // otherwise that write would close the unseen proposal through the backend status trigger.
        const current = await transport.request(cid, { method: 'GET', path: `/api/v1/tasks/${encodeURIComponent(L.t.server_id)}/proposals` });
        if (current.status !== 200) throw Object.assign(new Error('history'), { status: current.status });
        if ((current.json.proposals || []).some((item) => item.state === 'open' && item.id !== p.id)) {
          toast('Hay una propuesta nueva en esta tarea. No se deshizo.');
          return;
        }
        if (s.verb === 'applied') {
          const M = locate(id);
          const r = await transport.request(cid, { method: 'PATCH', path: '/api/v1/outline/tasks/' + encodeURIComponent(M.t.server_id), body: { status: s.prevStatus },
            headers: { 'X-Hermes-CSRF': '1', 'Idempotency-Key': uid(), 'If-Match': String(revisions.get(id) ?? M.t.revision ?? 0) } });
          if (r.status < 200 || r.status >= 300) throw Object.assign(new Error('status'), { status: r.status });
        }
        const r = await write(cid, `/api/v1/proposals/${encodeURIComponent(p.id)}/reopen`, {});
        if (r.status === 409) toast('Hay otra propuesta abierta en esta tarea. No se reabrió.');
        else if (r.status < 200 || r.status >= 300) throw Object.assign(new Error('reopen'), { status: r.status });
      } catch (e) { toast(e.status === 401 ? 'Inicia sesión para editar' : 'No se pudo deshacer.'); }
      finally { pendingWrites--; await refreshContext(cid, true); }
    });
  }
  function leaveQueue() { ui.queue = false; ui.queueOrder = null; ui.settled = {}; ui.changed.clear(); }
  function toggleQueue() {
    batches.open=false;
    flushDrafts(null);
    const on = !ui.queue;
    leaveQueue();
    ui.queue = on;
    ui.open = null;
    if (on) for (const c of visibleCtxs()) if (!c.later_loaded && c.later_total) loadLater(c.id);
    render();
    const first = on && $('.row');
    if (first) focusRow(first.dataset.id); else focusFk('queue');
  }
  /* Activity of the open task: earlier proposals and comments. Both routes must answer; otherwise nothing new shows. */
  const actLoading = new Set();
  function refreshOpenActivity(cid) {
    const L = ui.open && locate(ui.open.id);
    if (L && L.c.id === cid) loadActivity(L, true);
  }
  function loadActivity(L, force = false) {
    const id = L.t.id;
    if ((ui.act[id] && !force) || actLoading.has(id)) return;
    actLoading.add(id);
    const sid = encodeURIComponent(L.t.server_id);
    Promise.all([
      transport.request(L.c.id, { method: 'GET', path: `/api/tasks/${sid}/comments` }),
      transport.request(L.c.id, { method: 'GET', path: `/api/v1/tasks/${sid}/proposals` }),
    ]).then(([cm, pr]) => {
      if (cm.status !== 200 || pr.status !== 200) { ui.act[id] = { failed: true }; return; }
      for (const p of pr.json.proposals || []) fullProps.set(p.id, p);
      const prev = ui.act[id];
      ui.act[id] = { loaded: true, more: !!prev?.more, comments: cm.json.comments || [], history: (pr.json.proposals || []).filter((p) => p.state !== 'open') };
      if (!pendingWrites) render();
    }).catch(() => { ui.act[id] = { failed: true }; }).finally(() => actLoading.delete(id));
  }
  function sendComment(id) {
    const L = locate(id);
    const body = String(ui.cmtDraft[id] || '').trim();
    if (!L || !body) return;
    if (!writable(L.c)) { toast('Inicia sesión para editar'); return; }
    const a = ui.act[id];
    const tmp = { id: 'tmp-' + uid(), body, author: 'operador', author_kind: 'operator', created_at: Date.now() / 1000, pending: true };
    if (a && a.loaded) a.comments.push(tmp);
    delete ui.cmtDraft[id];
    render();
    focusFk('cmt:' + id);
    write(L.c.id, `/api/tasks/${encodeURIComponent(L.t.server_id)}/comments`, { body }).then((r) => {
      if (r.status < 200 || r.status >= 300) throw Object.assign(new Error('comment'), { status: r.status });
    }).catch((e) => {
      // Not saved: the text goes back into the box, never lost.
      ui.cmtDraft[id] = body;
      toast(e.status === 401 ? 'Inicia sesión para editar' : 'No se envió el comentario. El texto sigue en la caja.');
    }).finally(() => { const M = locate(id); if (M) loadActivity(M, true); else render(); });
  }
  function deleteComment(id, cmtId) {
    const L = locate(id);
    ui.delAsk = null;
    if (!L) return;
    const a = ui.act[id];
    if (a && a.loaded) a.comments = a.comments.filter((m) => String(m.id) !== String(cmtId));
    render();
    focusFk('cmt:' + id);
    write(L.c.id, `/api/comments/${encodeURIComponent(cmtId)}`, undefined, 'DELETE')
      .then((r) => toast(r.status >= 200 && r.status < 300 ? 'Comentario borrado' : 'No se borró el comentario.'))
      .catch(() => toast('No se borró el comentario.'))
      .finally(() => { const M = locate(id); if (M) loadActivity(M, true); });
  }

  function loadDetails() {
    if (!ui.open) return;
    { const A = locate(ui.open.id); if (A) loadActivity(A); }
    const L=locate(ui.open.id);if(!L || L.t.details_loaded || detailsLoading.has(L.t.id))return;
    detailsLoading.add(L.t.id);
    transport.request(L.c.id,{method:'GET',path:'/api/v1/outline/tasks/'+encodeURIComponent(L.t.server_id)}).then(r=>{
      if(r.status!==200)throw Error('details');
      L.t.body=r.json.description;L.t.detail_links=r.json.links;L.t.details_loaded=true;
      if(!pendingWrites)render();
    }).catch(()=>toast('No se pudieron cargar los detalles')).finally(()=>detailsLoading.delete(L.t.id));
  }
  function retainDrafts(before, after) {
    for (const c of after.contexts) for (const h of TASK_BUCKETS) for (const t of c.horizons[h]) {
      const old=before.contexts.find(x=>x.id===c.id)?.horizons[h].find(x=>x.id===t.id);
      if(old && old.title!==t.title) ui.editTitle={id:realId(t.id),draft:t.title};
      if(old && old.body!==t.body) {ui.descEdit=realId(t.id);ui.descDraft=t.body || '';}
      if(old) for(const x of t.checklist) {const prev=old.checklist.find(y=>y._k===x._k);if(!prev || prev.text!==x.text)ui.ckDraft[realId(t.id)+':'+x._k]=x.text;}
      if(!old && !t.server_id) ui.ctxAdd[c.id]={ctx:c.id,topic:t.topic_id,project:t.project_id,draft:t.title};
    }
  }
  async function send(cid,path,body,task,key,method='PATCH') {
    const rec=records.get(cid);
    const current=task && locate(realId(task.id))?.t;
    const r=await transport.request(cid,{method,path,body,headers:{'X-Hermes-CSRF':'1','Idempotency-Key':key,'If-Match':String(revisions.get(realId(task?.id)) ?? current?.revision ?? task?.revision ?? 0)}});
    if(r.status<200 || r.status>=300)throw Object.assign(new Error('write'),{status:r.status,contextId:cid,detail:r.json?.detail});
    const row=r.json?.row || r.json;
    if(current && row?.revision!==undefined) {current.revision=row.revision;revisions.set(current.id,row.revision);}
    if(r.json?.snapshot?.focus && ctxById(cid))ctxById(cid).focus=r.json.snapshot.focus;
    rec.etag=null;
    return r.json;
  }
  function persistDiff(before, after, options = {}) {
    if(!before)return;
    pendingWrites++;
    const keys=new Map(), completed=new Map(), sentBodies=new Map();
    const run=async()=>{
      let call=0, failed=false;
      const write=async(cid,path,body,task,method)=>{
        const n=call++;
        if(completed.has(n))return completed.get(n);
        if(!keys.has(n))keys.set(n,uid());
        const resolvedTask=task && {...task,id:realId(task.id)};
        const resolvedBody={...body};
        if(Object.hasOwn(resolvedBody,'focus_revision'))resolvedBody.focus_revision=ctxById(cid).focus?.revision || 0;
        if(!sentBodies.has(n))sentBodies.set(n,resolvedBody);
        const result=await send(cid,path,sentBodies.get(n),resolvedTask,keys.get(n),method);
        completed.set(n,result);
        return result;
      };
      try {
        const focusChanges=[];
        for(const c of after.contexts) for(const h of TASK_BUCKETS) for(const t of c.horizons[h]) {
          const previous=before.contexts.find(x=>x.id===c.id);
          const old=previous && TASK_BUCKETS.flatMap(k=>previous.horizons[k]).find(x=>x.id===t.id);
          if(old && old.focused!==t.focused)focusChanges.push({c,t});
        }
        focusChanges.sort((a,b)=>options.restoringFocus ? Number(a.t.focused)-Number(b.t.focused) : Number(b.t.focused)-Number(a.t.focused));
        for(const {c,t} of focusChanges)await write(c.id,'/api/v1/outline/tasks/'+encodeURIComponent(t.server_id),{focused:t.focused,focus_revision:0},t);
        for(const c of after.contexts) {
          const old=before.contexts.find(x=>x.id===c.id);if(!old)continue;
          const flat=x=>TASK_BUCKETS.flatMap(h=>x.horizons[h].map((t,i)=>({t,h,i})));
          const prev=flat(old),now=flat(c);
          for(const tp of c.topics) {
            const p=old.topics.find(x=>x.id===tp.id);
            if(!p) {
              const r=await write(c.id,'/api/v1/topics',{name:tp.name},null,'POST');
              aliases.set(tp.id,r.topic_id); const real=ctxById(c.id);
              const entry=real?.topics.find(x=>x.id===tp.id);if(entry)entry.id=r.topic_id;
              if(real)TASK_BUCKETS.forEach(h=>real.horizons[h].forEach(t=>{if(t.topic_id===tp.id)t.topic_id=r.topic_id;}));
              if(ui.ctxAdd[c.id]?.topic===tp.id)ui.ctxAdd[c.id].topic=r.topic_id;
            } else if(p.name!==tp.name) {
              const path='/api/v1/topics/'+encodeURIComponent(realId(tp.id));
              const r=await transport.request(c.id,{method:'GET',path});
              await write(c.id,path,{name:tp.name},{revision:r.json.revision});
            }
          }
          for(const {t,h,i} of now) {
            const p=prev.find(x=>realId(x.t.id)===realId(t.id));
            if(!p) {
              const body={title:t.title,horizon:h};if(t.project_id)body.project_id=t.project_id;if(t.topic_id)body.topic_id=realId(t.topic_id);
              const result=await write(c.id,'/api/v1/outline/tasks',body,null,'POST');
              const id=rowId(c.id,result.row.id);aliases.set(t.id,id);
              const L=locate(t.id);if(L){L.t.id=id;L.t.server_id=result.row.id;L.t.revision=result.row.revision;}
              // Creation cannot be undone: there is no deletion endpoint.
              if(L)revisions.set(id,result.row.revision);
              if(!document.activeElement?.matches('.new-in,.cc-in'))focusRow(id);continue;
            }
            const path='/api/v1/outline/tasks/'+encodeURIComponent(t.server_id || locate(realId(t.id))?.t.server_id);
            for(const field of ['title','status'])if(t[field]!==p.t[field])await write(c.id,path,{[field]:t[field]},t);
            if(h!==p.h)await write(c.id,path,{horizon:h},t);
            else if(keepsOrder(h) && i!==p.i)await write(c.id,path,{position:i},t);

            const metaPath='/api/v1/tasks/'+encodeURIComponent(t.server_id || locate(realId(t.id))?.t.server_id);
            for(const field of ['topic_id','due_date','starred'])if(t[field]!==p.t[field])await write(c.id,metaPath,{[field]:field==='topic_id' ? realId(t[field]) : t[field]},t);
            if(t.body!==p.t.body)await write(c.id,metaPath,{description:t.body || ''},t);
            if(t.project_id!==p.t.project_id)await write(c.id,'/api/tasks/'+encodeURIComponent(t.server_id || locate(realId(t.id))?.t.server_id)+'/project',{project_id:t.project_id},t);
            let ck=p.t.checklist.map(x=>({...x}));
            for(let n=ck.length-1;n>=0;n--)if(!t.checklist.some(x=>x._k===ck[n]._k)){await write(c.id,path,{checklist:{op:'remove',index:n}},t);ck.splice(n,1);}
            for(let n=0;n<t.checklist.length;n++){
              const x=t.checklist[n],at=ck.findIndex(y=>y._k===x._k);
              if(at<0 && !x.text.trim())continue;
              if(at<0){await write(c.id,path,{checklist:{op:'add',index:n,text:x.text,done:x.done}},t);ck.splice(n,0,x);}
              else {if(ck[at].text!==x.text)await write(c.id,path,{checklist:{op:'rename',index:at,text:x.text}},t);if(ck[at].done!==x.done)await write(c.id,path,{checklist:{op:'toggle',index:at}},t);}
            }
          }
        }
        for(const c of after.contexts)await refreshContext(c.id,true);
        for(const c of after.contexts)for(const h of TASK_BUCKETS)for(const t of c.horizons[h])failedDrafts.delete(realId(t.id));
      } catch(e) {
        failed=true;
        data=clone(before);
        for(const c of after.contexts)await refreshContext(c.id,true);
        retainDrafts(clone(data),after);
        for(const c of after.contexts)for(const h of TASK_BUCKETS)for(const t of c.horizons[h]) {
          const current=locate(realId(t.id));if(!current)continue;
          const draft={};
          for(const field of ['due_date','starred','topic_id','project_id','checklist'])if(JSON.stringify(current.t[field])!==JSON.stringify(t[field]))draft[field]=clone(t[field] ?? null);
          if(Object.keys(draft).length)failedDrafts.set(current.t.id,draft);
        }
        retryWrite=()=>{pendingWrites++;queued=queued.then(run);};
        if(e.status===401){const c=ctxById(e.contextId);if(c)c.can_write=false;toast('Inicia sesión para editar');}
        else if(e.status===409&&e.detail==='Ya existe un topic con ese nombre.')toast(e.detail);
        else if([409,412,428].includes(e.status))toast('La tarea cambió en otro lugar. Tu borrador se conserva.');
        else toast(e.status ? 'No se guardó el cambio.' : 'Sin conexión. Reintentar');
        $('#toast').insertAdjacentHTML('beforeend','<button type="button" data-retry-write>Reintentar</button>');
      } finally {
        pendingWrites--;
        if(!pendingWrites) {
          render();
          if(failed && ui.editTitle)focusFk('title:'+ui.editTitle.id);
          else if(failed && ui.descEdit)focusFk('desc:'+ui.descEdit);
        }
      }
    };
    // Let the native change event finish before a write can replace its checkbox.
    queued=queued.then(() => new Promise(resolve => setTimeout(resolve,0))).then(run);
  }
  async function start() {
    try {
      const contexts=nativeHost ? await nativeHost.contexts() : [{id:'own',label:'Mis tareas'}];
      contexts.forEach(addCached);render();
      await Promise.all(contexts.map(c=>refreshContext(c.id)));
      batchLink();
    } catch {toast('No se pudieron cargar los contextos');}
  }
  function refreshAll(){if(!pendingWrites)for(const c of data.contexts)refreshContext(c.id);}
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshAll();});
  document.addEventListener('click',()=>{if(prefs.h==='later')for(const c of data.contexts)loadLater(c.id);});
  setInterval(()=>{if(!document.hidden)refreshAll();},30000);
  setInterval(()=>{
    const f=focusedTask(),el=$('[data-focus-timer]');
    const t=f?.c.focus?.timing?.[f.t.server_id];if(!el || !t)return;
    const s=t.accumulated_seconds+(t.started_at?Math.max(0,Date.now()/1000-t.started_at):0);
    el.textContent=Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
  },1000);
  render();
  start();
})();
