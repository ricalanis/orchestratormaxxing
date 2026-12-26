/* Synthetic prototype data and extended host; no real service or database. */
function installProposalHost(options = {}) {
  const NOW = Math.floor(Date.now() / 1000);
  const MIN = 60, HOUR = 3600, DAY = 86400;
  const ts = (ago) => NOW - ago;
  const day = (d) => { const x = new Date(); x.setDate(x.getDate() + d); return x.toISOString().slice(0, 10); };

  /* ---------- the invented dataset: two contexts, 30 tasks ---------- */
  const W = { alertas: 't_w1', fact: 't_w2', rep: 't_w3', acc: 't_w4', doc: 't_w5', carga: 't_w6' };
  const WP = { plat: ['p_w1', 'Plataforma'], ventas: ['p_w2', 'Ventas'], soporte: ['p_w3', 'Soporte'], inbox: ['p_w4', 'Inbox trabajo'], datos: ['p_w5', 'Datos'] };
  const PP = { casa: ['p_p1', 'Casa'], fin: ['p_p2', 'Finanzas'], salud: ['p_p3', 'Salud'], viaje: ['p_p4', 'Viaje de marzo'], inbox: ['p_p5', 'Inbox personal'], coche: ['p_p6', 'Coche'] };
  const task = (id, title, status, proj, topic = null, extra = {}) => ({
    id, title, status, project_id: proj[0], project: proj[1], topic_id: topic, due_date: null, starred: false, focused: false,
    checklist: [], body: null, ...extra,
  });
  const DATA = {
    schema: 'outline-prototype', status_values: ['backlog', 'todo', 'ready', 'in_progress', 'blocked', 'review', 'done', 'cancelled'],
    contexts: [
      { id: 'work', label: 'Trabajo', group_by: 'topic',
        topics: [{ id: W.alertas, name: 'Alertas' }, { id: W.fact, name: 'Facturación' }, { id: W.rep, name: 'Reportes' }, { id: W.acc, name: 'Accesos' }, { id: W.doc, name: 'Documentación' }, { id: W.carga, name: 'Pruebas de carga' }],
        projects: Object.values(WP).map(([id, name]) => ({ id, name })),
        horizons: {
          today: [
            task('w01', 'Revisar los registros de error del despliegue de anoche', 'ready', WP.plat, W.alertas, { body: 'Buscar los errores repetidos y anotar cuáles vienen del cambio de configuración.' }),
            task('w02', 'Responder la consulta de soporte sobre facturas duplicadas', 'ready', WP.soporte, W.fact, { due_date: day(0) }),
          ],
          week: [
            task('w03', 'Migrar las alertas del servidor de colas al canal nuevo', 'in_progress', WP.plat, W.alertas, { body: 'Mover las 12 alertas al canal nuevo sin perder el historial. Probar cada una con un aviso falso.', checklist: [{ text: 'Copiar las reglas', done: true }, { text: 'Probar avisos falsos', done: true }, { text: 'Apagar el canal viejo', done: false }] }),
            task('w04', 'Ajustar el umbral de la alerta de disco para que no avise de noche', 'ready', WP.plat, W.alertas),
            task('w05', 'Preparar el entorno de pruebas para la carga de fin de mes', 'in_progress', WP.datos, W.carga, { focused: true, due_date: day(4), body: 'Copiar la configuración de staging, ajustar los tamaños y dejar listo el guion de carga con datos de ejemplo.' }),
            task('w06', 'Cerrar la conciliación de facturas de octubre', 'ready', WP.ventas, W.fact, { due_date: day(2) }),
            task('w07', 'Escribir la guía de acceso para personas nuevas del equipo', 'ready', WP.soporte, W.doc),
            task('w08', 'Revisar los permisos de las cuentas de servicio que no se usan', 'blocked', WP.plat, W.acc),
            task('w09', 'Actualizar el tablero de ventas con las cifras de la semana', 'done', WP.ventas, W.rep),
          ],
          next: [
            task('w10', 'Enviar el reporte semanal de incidentes al equipo', 'ready', WP.soporte, W.rep),
            task('w11', 'Medir el tiempo de respuesta de la búsqueda con 10 mil registros', 'ready', WP.datos, W.carga),
            task('w12', 'Definir quién aprueba los accesos de administrador', 'ready', WP.plat, W.acc),
            task('w13', 'Ordenar la carpeta de contratos de proveedores', 'ready', WP.inbox),
            task('w14', 'Documentar cómo se restaura una copia de seguridad', 'ready', WP.plat, W.doc),
            task('w15', 'Comparar dos proveedores de envío de correo', 'backlog', WP.ventas),
          ],
          later: [
            task('w16', 'Revisar el plan de vacaciones del equipo para diciembre', 'ready', WP.inbox),
            task('w17', 'Probar la exportación de facturas en el formato nuevo', 'ready', WP.ventas, W.fact),
            task('w18', 'Retirar el servidor de pruebas viejo', 'done', WP.plat),
            task('w19', 'Explorar un tablero de costos por cliente', 'backlog', WP.datos, W.rep),
          ],
        },
        later_total: 4, week_group_order: [] },
      { id: 'personal', label: 'Personal', group_by: 'project', topics: [],
        projects: Object.values(PP).map(([id, name]) => ({ id, name })),
        horizons: {
          today: [],
          week: [
            task('q01', 'Renovar el dominio de la página personal', 'ready', PP.fin, null, { due_date: day(1) }),
            task('q02', 'Agendar la revisión del coche antes del viaje', 'ready', PP.coche, null, { due_date: day(5) }),
            task('q03', 'Llamar al plomero por la fuga del baño', 'in_progress', PP.casa),
            task('q04', 'Comprar el regalo de cumpleaños de la abuela', 'done', PP.inbox),
          ],
          next: [
            task('q05', 'Comparar seguros de gastos médicos', 'ready', PP.salud),
            task('q06', 'Reservar el hotel para el viaje de marzo', 'ready', PP.viaje),
            task('q07', 'Pagar la tenencia', 'ready', PP.coche, null, { due_date: day(20) }),
            task('q08', 'Cambiar el filtro del purificador de aire', 'ready', PP.casa),
          ],
          later: [
            task('q09', 'Elegir la pintura para el estudio', 'backlog', PP.casa),
            task('q10', 'Revisar los gastos del año para la declaración', 'backlog', PP.fin),
            task('q11', 'Hacer el chequeo anual', 'done', PP.salud),
          ],
        },
        later_total: 3, week_group_order: [] },
    ],
  };
  const T3_THREAD = 'th-7f3a';
  /* Proposals: 7 open from 4 members (claude@sun, codex@earth, grokbot for task-ops and chief, codex@ubuntu
   * for dot); task w05 also holds three earlier ones. Reasons: Spanish, at most 280 characters. */
  const P = (id, cid, task_id, status, reason, author, origin, ago, extra = {}) => ({ id, cid, task_id, status, reason, author, origin, created_at: ts(ago), state: 'open', resolved_at: null, resolved_by: null, ...extra });
  const PROPOSALS = [
    P('p_h1', 'work', 'w05', 'in_progress', 'Empiezo hoy: ya tengo acceso a staging y copio la configuración.', 'codex@earth', { machine: 'earth', harness: 'codex' }, 5 * DAY, { state: 'applied', resolved_at: ts(5 * DAY - HOUR), resolved_by: 'operator', task_status_when_proposed: 'ready' }),
    P('p_h2', 'work', 'w05', 'review', 'El entorno quedó listo y la prueba corta pasó; propongo revisarlo antes de la carga grande.', 'claude@sun', { machine: 'sun', harness: 'claude-code' }, 3 * DAY, { state: 'dismissed', resolved_at: ts(3 * DAY - 2 * HOUR), resolved_by: 'operator', task_status_when_proposed: 'in_progress' }),
    P('p_h3', 'work', 'w05', 'blocked', 'El guion de carga falla al leer los datos de ejemplo; espero la versión corregida.', 'grokbot', { on_behalf_of: 'task-ops' }, 1 * DAY, { state: 'superseded', resolved_at: ts(2 * HOUR), task_status_when_proposed: 'in_progress' }),
    P('p_1', 'work', 'w03', 'review', 'Terminé la migración en la rama alertas-canal-nuevo y pasan las 42 pruebas. Falta que alguien revise el cambio antes de mezclarlo.', 'claude@sun', { machine: 'sun', harness: 't3-code', thread_id: T3_THREAD, url: '#t3' }, 12 * MIN),
    P('p_2', 'work', 'w04', 'in_progress', 'Empecé a revisar el historial de la alerta de disco; sigo con esto en el thread.', 'claude@sun', { machine: 'sun', harness: 'claude-code', thread_id: 'th-21c9' }, 40 * MIN),
    P('p_3', 'work', 'w05', 'blocked', 'La clave de acceso al entorno de pruebas venció y no puedo seguir. Hace falta renovarla antes de la carga de fin de mes.', 'codex@earth', { machine: 'earth', harness: 'codex' }, 2 * HOUR),
    P('p_6', 'personal', 'q01', 'done', 'Ya pagué la renovación del dominio y llegó el recibo por correo.', 'codex@ubuntu', { machine: 'ubuntu', harness: 'codex', on_behalf_of: 'dot' }, 3 * HOUR),
    P('p_4', 'work', 'w10', 'done', 'El reporte semanal ya se envió el lunes; la tarea quedó cumplida.', 'grokbot', { on_behalf_of: 'task-ops' }, 5 * HOUR),
    P('p_5', 'work', 'w07', 'cancelled', 'Esta guía ya existe en el manual de bienvenida, sección 3. Escribir otra dejaría dos versiones distintas.', 'grokbot', { on_behalf_of: 'chief' }, 1 * DAY),
    P('p_7', 'personal', 'q09', 'ready', 'Ya están las tres cotizaciones de pintura; se puede decidir esta semana.', 'codex@ubuntu', { machine: 'ubuntu', harness: 'codex', on_behalf_of: 'dot' }, 2 * DAY),
  ];
  const C = (id, cid, task_id, body, author, ago) => ({ id, cid, task_id, body, author, author_kind: author === 'operador' ? 'operator' : 'agent', created_at: ts(ago) });
  const COMMENTS = [
    C('c_1', 'work', 'w05', 'Arranco: copio la configuración de staging y ajusto los tamaños.', 'codex@earth', 5 * DAY - 2 * HOUR),
    C('c_2', 'work', 'w05', 'No lo pases a revisión todavía; primero quiero ver la prueba con datos de ejemplo completos.', 'operador', 3 * DAY - 3 * HOUR),
    C('c_3', 'work', 'w05', 'Dejé el comando listo para cuando esté la clave nueva:\ncarga --perfil fin-de-mes --datos ejemplo', 'codex@earth', 2 * HOUR - 5 * MIN),
    C('c_4', 'work', 'w03', 'Resumen: cambié 4 archivos y pasan 42 pruebas. El detalle está en el thread.', 'claude@sun', 12 * MIN),
    C('c_5', 'personal', 'q01', 'El recibo quedó guardado en la carpeta de Finanzas.', 'codex@ubuntu', 3 * HOUR),
  ];

  /* ---------- the fake (same contract as tests/outline/fake-host.cjs, plus proposals and comments) ---------- */
  function installHost(dataset) {
    if (window.OutlineHost) return;
    const clone = (x) => JSON.parse(JSON.stringify(x));
    const H = ['today', 'week', 'next', 'later'];
    const states = clone(dataset.contexts);
    const calls = [], responses = new Map();
    const proposals = clone(PROPOSALS), comments = clone(COMMENTS);
    let serial = 0;
    if (options.text) {
      const p = proposals.find(p => p.id === 'p_1');
      Object.assign(p, {reason: options.text, author: options.text,
        origin: {on_behalf_of: options.text, machine: options.text, harness: options.text,
          url: 'javascript:window.__injected=1'}});
      comments.push({id: 91, cid: 'work', task_id: 'w03', body: options.text,
        author: options.text, author_kind: 'agent', created_at: NOW});
    }
    for (const c of states) {
      c.can_write = true; c.version = 1; c.focus = { revision: 0, timing: {} };
      for (const h of H) for (const t of c.horizons[h]) {
        t.revision = 1;
        if (t.focused) c.focus.timing[t.id] = { started_at: NOW - 25 * MIN, accumulated_seconds: 0 };
      }
    }
    const find = (c, id) => { for (const h of H) { const i = c.horizons[h].findIndex((t) => t.id === id); if (i >= 0) return { h, i, t: c.horizons[h][i] }; } return null; };
    const openOf = (cid, tid) => proposals.find((p) => p.cid === cid && p.task_id === tid && p.state === 'open');
    const pub = (p) => { const { cid, ...rest } = p; return clone(rest); };
    const rowOf = (c, t) => { const p = openOf(c.id, t.id); return { ...clone(t), proposal: p ? { id: p.id, status: p.status, reason: p.reason, author: p.author, created_at: p.created_at, on_behalf_of: p.origin?.on_behalf_of || null } : null }; };
    const snapshot = (c) => ({ ...clone(c), horizons: Object.fromEntries(H.map((h) => [h, h === 'later' ? [] : c.horizons[h].map((t) => rowOf(c, t))])), later: { count: c.horizons.later.length }, peer: {}, proposals_open: proposals.filter((p) => p.cid === c.id && p.state === 'open').length });
    const response = (status, json, headers = {}) => ({ status, json: clone(json), headers });
    /* Rule 3: a person's status write closes the open proposal: applied when it matches, superseded otherwise. */
    const closeOnStatus = (c, t) => { const p = openOf(c.id, t.id); if (p) { p.state = p.status === t.status ? 'applied' : 'superseded'; p.resolved_at = Date.now() / 1000; p.resolved_by = p.state === 'applied' ? 'operator' : null; } };
    /* What an agent does through its own token: comment, and propose (rule 2: last one wins). */
    const agent = {
      propose(cid, tid, status, reason, author, origin = {}) {
        const c = states.find((x) => x.id === cid); const L = c && find(c, tid);
        if (!L) return { status: 404 };
        if (L.t.status === status) return { status: 409 };
        const prior = openOf(cid, tid);
        if (prior) { prior.state = 'superseded'; prior.resolved_at = Date.now() / 1000; }
        const p = { id: 'p_new_' + (++serial), cid, task_id: tid, status, reason, author, origin, task_status_when_proposed: L.t.status, created_at: Date.now() / 1000, state: 'open', resolved_at: null, resolved_by: null };
        proposals.push(p); c.version++;
        return { status: 201, proposal: pub(p) };
      },
      comment(cid, tid, body, author) {
        const c = states.find((x) => x.id === cid);
        comments.push({ id: 'c_new_' + (++serial), cid, task_id: tid, body, author, author_kind: 'agent', created_at: Date.now() / 1000 });
        c.version++;
      },
      setStatus(cid, tid, status) { const c = states.find((x) => x.id === cid); const L = find(c, tid); L.t.status = status; L.t.revision++; closeOnStatus(c, L.t); c.version++; },
    };
    const api = window.__host = { states, calls, failure: null, snapshot, find, proposals, comments, agent };
    window.OutlineHost = {
      contexts: async () => states.map(({ id, label }) => ({ id, label })),
      request: async (cid, q) => {
        const c = states.find((x) => x.id === cid); calls.push(clone({ cid, ...q }));
        const url = new URL(q.path, 'http://127.0.0.1'); const p = url.pathname, body = q.body || {}, headers = q.headers || {};
        if (!c) return response(404, {});
        let m;
        if (q.method === 'GET' && options.legacy &&
            (/\/comments$/.test(p) || /\/proposals(?:$|\/)/.test(p))) return response(options.legacy, {});
        if (q.method === 'GET') {
          if (p === '/api/v1/outline') return headers['If-None-Match'] === String(c.version) ? response(304, null) : response(200, snapshot(c), { etag: String(c.version) });
          if (p === '/api/v1/outline/later') { const cursor = +url.searchParams.get('cursor'), limit = +url.searchParams.get('limit'); const rows = c.horizons.later; return response(200, { rows: rows.slice(cursor, cursor + limit).map((t) => rowOf(c, t)), cursor: cursor + limit < rows.length ? cursor + limit : null, count: rows.length }); }
          if (p === '/api/v1/proposals') { const st = url.searchParams.get('state'); const list = proposals.filter((x) => x.cid === cid && (!st || x.state === st)).sort((a, b) => b.created_at - a.created_at).map(pub); return response(200, { proposals: list, count: list.length }); }
          if ((m = /^\/api\/v1\/tasks\/([^/]+)\/proposals$/.exec(p))) { const tid = decodeURIComponent(m[1]); if (!find(c, tid)) return response(404, {}); return response(200, { proposals: proposals.filter((x) => x.cid === cid && x.task_id === tid).sort((a, b) => b.created_at - a.created_at).map(pub) }); }
          if ((m = /^\/api\/tasks\/([^/]+)\/comments$/.exec(p))) { const tid = decodeURIComponent(m[1]); if (!find(c, tid)) return response(404, {}); return response(200, { comments: comments.filter((x) => x.cid === cid && x.task_id === tid).map(pub) }); }
          if (p.startsWith('/api/v1/topics/')) return response(200, c.topics.find((t) => t.id === decodeURIComponent(p.split('/').pop())) || {});
          const item = find(c, decodeURIComponent(p.split('/').pop()));
          return response(item ? 200 : 404, item ? { description: item.t.body || '', links: item.t.id === 'w03' ? [{ thread_id: T3_THREAD }] : [] } : {});
        }
        if (headers['X-Hermes-CSRF'] !== '1' || !headers['Idempotency-Key']) return response(428, {});
        const key = cid + ':' + headers['Idempotency-Key'];
        const signature = JSON.stringify([q.method, q.path, body]);
        if (responses.has(key)) { const prior = responses.get(key); return prior.signature === signature ? clone(prior.response) : response(409, {}); }
        if (api.failure && (!api.failure.cid || api.failure.cid === cid) && (!api.failure.field || Object.hasOwn(body, api.failure.field))) { const failure = api.failure; api.failure = null; if (failure.network) throw Error('offline'); return response(failure.status || 409, {}); }
        if (!c.can_write) return response(401, {});
        let result, status = 200;
        if ((m = /^\/api\/v1\/proposals\/([^/]+)\/(apply|dismiss|reopen)$/.exec(p)) && q.method === 'POST') {
          const pr = proposals.find((x) => x.cid === cid && x.id === decodeURIComponent(m[1]));
          if (!pr) return response(404, {});
          const L = find(c, pr.task_id);
          if (m[2] === 'reopen') {
            if (pr.state !== 'applied' && pr.state !== 'dismissed') return response(409, {});
            if (openOf(cid, pr.task_id)) return response(409, {});
            pr.state = 'open'; pr.resolved_at = null; pr.resolved_by = null;
          } else {
            if (pr.state !== 'open') return response(409, {});
            if (m[2] === 'apply') { L.t.status = pr.status; L.t.revision++; }
            pr.state = m[2] === 'apply' ? 'applied' : 'dismissed'; pr.resolved_at = Date.now() / 1000; pr.resolved_by = 'operator';
          }
          result = pub(pr);
        } else if ((m = /^\/api\/v1\/tasks\/([^/]+)\/proposals$/.exec(p)) && q.method === 'POST') {
          const r = agent.propose(cid, decodeURIComponent(m[1]), body.status, body.reason, 'operador', body.origin || {});
          if (r.status !== 201) return response(r.status, {});
          status = 201; result = r.proposal;
        } else if ((m = /^\/api\/tasks\/([^/]+)\/comments$/.exec(p)) && q.method === 'POST') {
          const tid = decodeURIComponent(m[1]); if (!find(c, tid)) return response(404, {});
          if (!String(body.body || '').trim()) return response(422, {});
          const cm = { id: 'c_new_' + (++serial), cid, task_id: tid, body: body.body, author: 'operador', author_kind: 'operator', created_at: Date.now() / 1000 };
          comments.push(cm); status = 201; result = pub(cm);
        } else if ((m = /^\/api\/comments\/([^/]+)$/.exec(p)) && q.method === 'DELETE') {
          const i = comments.findIndex((x) => x.cid === cid && String(x.id) === decodeURIComponent(m[1]));
          if (i < 0) return response(404, {});
          comments.splice(i, 1); result = {};
        } else if (q.method === 'POST' && p === '/api/v1/topics') { const t = { id: 'topic-created-' + (++serial), name: body.name, revision: 1 }; c.topics.push(t); result = { topic_id: t.id, ...t }; }
        else if (p.startsWith('/api/v1/topics/')) { const t = c.topics.find((x) => x.id === decodeURIComponent(p.split('/').pop())); if (!t) return response(404, {}); if (Number(headers['If-Match']) !== (t.revision || 0)) return response(412, {}); Object.assign(t, body, { revision: (t.revision || 0) + 1 }); result = t; }
        else if (q.method === 'POST') { const t = { id: 'created-' + (++serial), title: body.title, status: 'ready', revision: 1, topic_id: body.topic_id || null, project_id: body.project_id || null, project: c.projects.find((x) => x.id === body.project_id)?.name || '', checklist: [], body: null, focused: false, starred: false }; c.horizons[body.horizon].push(t); result = { row: t }; }
        else {
          const id = decodeURIComponent(p.split('/')[p.endsWith('/project') ? 3 : p.split('/').length - 1]); const L = find(c, id); if (!L) return response(404, {});
          if (Number(headers['If-Match']) !== L.t.revision) return response(412, {});
          if (p.startsWith('/api/v1/outline/tasks/') && Object.keys(body).filter((x) => x !== 'focus_revision').length !== 1) return response(422, {});
          const t = L.t;
          if (body.focused !== undefined) { if (body.focus_revision !== c.focus.revision) return response(409, {}); c.focus.revision++; t.focused = body.focused; if (body.focused) { for (const h of H) for (const other of c.horizons[h]) if (other !== t) other.focused = false; c.focus.timing[t.id] = { started_at: Date.now() / 1000, accumulated_seconds: 0 }; } }
          else if (body.horizon) { c.horizons[L.h].splice(L.i, 1); c.horizons[body.horizon].push(t); }
          else if (body.position !== undefined) { c.horizons[L.h].splice(L.i, 1); c.horizons[L.h].splice(body.position, 0, t); }
          else if (body.checklist) { const x = body.checklist, ck = t.checklist; if (x.op === 'add') { if (!x.text.trim()) return response(422, {}); ck.splice(x.index ?? ck.length, 0, { text: x.text, done: !!x.done }); } else if (x.op === 'remove') ck.splice(x.index, 1); else if (x.op === 'rename') ck[x.index].text = x.text; else ck[x.index].done = !ck[x.index].done; }
          else { const was = t.status; Object.assign(t, body); if (body.description !== undefined) t.body = body.description; if (body.project_id) t.project = c.projects.find((x) => x.id === body.project_id)?.name || ''; if (body.status !== undefined && body.status !== was) closeOnStatus(c, t); }
          t.revision++; result = { row: clone(t), snapshot: { focus: clone(c.focus) } };
        }
        c.version++; const r = response(status, result); responses.set(key, { signature, response: clone(r) }); return r;
      },
    };
    window.fetch = () => { throw Error('fetch forbidden with OutlineHost'); };
  }

  installHost(DATA);
}
module.exports = {installProposalHost};
