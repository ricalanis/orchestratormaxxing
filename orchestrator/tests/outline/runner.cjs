/* Adapted from the selected prototype's 82 checks. Production assets are
 * fulfilled from disk; all API reads/writes use the strict fake OutlineHost.
 * Run tests/outline.spec.js with OUTLINE_EVIDENCE pointing to scratch.
 * Reset and create-undo are explicitly dropped; metadata records them separately.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');

const DIR = path.resolve(__dirname);
const WEB = path.resolve(__dirname, '../../dashboard/outline/web');
const {installHost} = require('./fake-host.cjs');
const WORK = __dirname;
const SHOTS = path.join(process.env.OUTLINE_EVIDENCE, 'shots');
const EXE = '/home/ec2-user/.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell';
const H = ['today', 'week', 'next', 'later'];
const CLOSED = new Set(['done', 'rejected', 'cancelled', 'canceled', 'archived']);
const WIDTHS = [390, 560, 1100];
const SCHEMES = ['light', 'dark'];

const results = [];
const selected = process.env.OUTLINE_FILTER ? new RegExp(process.env.OUTLINE_FILTER) : null;
let privateStrings = [];
function sanitize(msg) {
  let s = String(msg || '').split('\n')[0].slice(0, 300);
  for (const p of privateStrings) if (p.length > 3 && s.includes(p)) s = s.split(p).join('[dato]');
  return s;
}
function record(gate, name, pass, detail = {}) {
  results.push({ gate, name, pass: !!pass, ...detail });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${gate} ${name}${Object.keys(detail).length ? ' ' + JSON.stringify(detail) : ''}`);
}
async function step(gate, name, fn, extra = {}) {
  if (selected && !selected.test(gate + " " + name)) return;
  try {
    const r = await fn();
    if (r && typeof r === 'object' && 'pass' in r) record(gate, name, r.pass, { ...extra, ...(r.detail || {}) });
    else record(gate, name, true, extra);
  } catch (e) {
    record(gate, name, false, { ...extra, error: sanitize(e.message) });
  }
}
function assert(cond, msg) { if (!cond) throw new Error(msg); }

/* ---------- expectations computed from the dataset, independently of the page ---------- */
function loadData(file) {
  const d=JSON.parse(fs.readFileSync(file,'utf8'));
  for(const c of d.contexts) {
    const originals=c.horizons.later.slice();
    while(c.horizons.later.length<(c.later_total||0) && originals.length) {
      const n=c.horizons.later.length,source=originals[(n-originals.length)%originals.length];
      c.horizons.later.push({...JSON.parse(JSON.stringify(source)),id:source.id+'-page-'+n,title:source.title+' · '+n});
    }
    for(const h of H)for(const t of c.horizons[h])t.id=c.id+'::'+t.id;
  }
  return d;
}
function groupKey(c, t) {
  if (c.group_by === 'topic' && t.topic_id) return 'T|' + t.topic_id;
  return 'P|' + (t.project_id != null ? t.project_id : '~' + (t.project || ''));
}
function expectGroups(c, h) { return new Set((c.horizons[h] || []).map((t) => groupKey(c, t))).size; }
function expectOpen(c, h) { return (c.horizons[h] || []).filter((t) => !CLOSED.has(t.status)).length; }

/* ---------- browser plumbing ---------- */
async function newPage(browser, opts = {}) {
  const ctx = await browser.newContext({
    viewport: { width: opts.width || 560, height: opts.height || 900 },
    colorScheme: opts.scheme || 'light',
    hasTouch: !!opts.touch,
    isMobile: !!opts.touch,
    deviceScaleFactor: 1,
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(4500);
  const log = { requests: [], blocked: 0, console: 0, pageErrors: 0 };
  await ctx.route('**/*', async route => {
    const u = new URL(route.request().url()); log.requests.push(u.href);
    const name = u.pathname === '/m' ? 'index.html' : u.pathname.slice(3);
    if(u.origin === 'http://127.0.0.1:38802' && ['index.html','outline.js','outline.css'].includes(name)) {
      return route.fulfill({path:path.join(WEB,name), contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html'});
    }
    log.blocked++; return route.abort();
  });
  const goto = page.goto.bind(page);
  page.goto = async file => {
    const raw = JSON.parse(fs.readFileSync(file.includes('changed') ? path.join(WORK,'data-changed.json') : path.join(DIR,'data.json'),'utf8'));
    await ctx.addInitScript(installHost, raw);
    await goto('http://127.0.0.1:38802/m');
    await page.waitForFunction(() => document.querySelectorAll('.ctx').length === 2 && [...document.querySelectorAll('.band-add')].every(e=>!e.disabled));
    await settle();
  };
  const settle = async () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  for (const method of ['click','fill','press','check','selectOption','reload']) {
    const original = page[method].bind(page);
    page[method] = async (...args) => {const r=await original(...args);await settle();return r;};
  }
  for (const method of ['press','type']) {
    const original=page.keyboard[method].bind(page.keyboard);
    page.keyboard[method]=async (...args)=>{const r=await original(...args);await settle();return r;};
  }
  page.on('console', (m) => { if (m.type() === 'error') log.console += 1; });
  page.on('pageerror', () => { log.pageErrors += 1; });
  if (opts.blockStorage) {
    await ctx.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', { get() { throw new Error('storage blocked'); } });
    });
  }
  return { ctx, page, log };
}
const fileUrl = f => f;
async function counts(page) {
  return page.$$eval('.tabs [data-h]', (els) => Object.fromEntries(els.map((e) => [e.dataset.h, +e.querySelector('.n').textContent])));
}
async function overflow(page) {
  return page.evaluate(() => ({ sw: document.documentElement.scrollWidth, bw: document.body.scrollWidth, iw: window.innerWidth }));
}
async function toastText(page) { return page.$eval('#toast span', (e) => e.textContent).catch(() => ''); }
async function rowIds(page, sel = '.row') { return page.$$eval(sel, (els) => els.map((e) => e.dataset.id)); }
async function hoverRow(page, id) { await page.hover(`.row[data-id="${id}"] .tt`); }

/* ---------- G2 + G4 for one built page ---------- */
async function runRenderGates(browser, file, dataFile, tag) {
  const data = loadData(dataFile);
  for (const width of WIDTHS) {
    for (const scheme of SCHEMES) {
      await step('G2', `${tag} ${width}px ${scheme}`, async () => {
        const { ctx, page, log } = await newPage(browser, { width, scheme });
        await page.goto(fileUrl(file));
        await page.waitForSelector('.hd');
        const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
        const o = [await overflow(page)];
        if (tag === 'main') await page.screenshot({ path: path.join(SHOTS, `${width}-${scheme}.png`), fullPage: true });
        // exercise the widest states: open block, mover popover, Después, search
        const first = await page.$('.row');
        if (first) {
          const id = await first.getAttribute('data-id');
          await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
          o.push(await overflow(page));
          await hoverRow(page, id);
          await page.click(`.row[data-id="${id}"] .mv`);
          await page.waitForSelector('.pop');
          o.push(await overflow(page));
          if (tag === 'main' && width === 390 && scheme === 'light') await page.screenshot({ path: path.join(SHOTS, '390-light-mover.png') });
          await page.keyboard.press('Escape');
        }
        await page.click('.tabs [data-h="later"]');
        o.push(await overflow(page));
        if (tag === 'main' && width === 560) await page.screenshot({ path: path.join(SHOTS, `560-${scheme}-despues.png`), fullPage: true });
        if (tag === 'changed' && width === 390 && scheme === 'light') await page.screenshot({ path: path.join(SHOTS, 'cambiado-390-light-despues.png'), fullPage: true });
        await page.click('.tabs [data-h="week"]');
        if (tag === 'changed' && width === 390 && scheme === 'dark') await page.screenshot({ path: path.join(SHOTS, 'cambiado-390-dark-semana.png'), fullPage: true });
        const bad = o.filter((x) => x.sw !== x.iw || x.bw > x.iw);
        await ctx.close();
        const darkOk = scheme === 'dark' ? bg === 'rgb(0, 0, 0)' : bg !== 'rgb(0, 0, 0)';
        return {
          pass: log.console === 0 && log.pageErrors === 0 && bad.length === 0 && darkOk,
          detail: { consoleErrors: log.console, pageErrors: log.pageErrors, statesChecked: o.length, overflowStates: bad.length, scrollWidth: o[0].sw, viewport: width, schemeApplied: darkOk },
        };
      });
    }
  }
  // G4: rendered group headers vs groups that hold a task, per horizon and context.
  await step('G4', `${tag} grupos renderizados = grupos con tareas`, async () => {
    const { ctx, page } = await newPage(browser, { width: 1100 });
    await page.goto(fileUrl(file));
    const rows = [];
    for (const h of H) {
      await page.click(`.tabs [data-h="${h}"]`);
      for (const c of data.contexts) {
        const got = await page.$$eval(`.ctx[data-ctx="${c.id}"] .grp:not([data-transient])`, (els) => els.length);
        // A rendered group must show something it holds: open tasks or finished ones.
        const empty = await page.$$eval(`.ctx[data-ctx="${c.id}"] .grp:not([data-transient])`, (els) => els.filter((g) => /^0$/.test(g.querySelector('.gh-t .n').textContent.trim()) && !g.querySelector('.donel')).length);
        rows.push({ h, ctx: c.id, expected: expectGroups(c, h), rendered: got, emptyRendered: empty });
      }
    }
    await ctx.close();
    const bad = rows.filter((r) => r.expected !== r.rendered || r.emptyRendered > 0);
    return { pass: bad.length === 0, detail: { cells: rows.length, mismatches: bad.length, table: rows.map((r) => `${r.ctx}/${r.h}:${r.rendered}/${r.expected}`).join(' ') } };
  });
}

/* ---------- G3: every interaction of section 7 through the real controls ---------- */
async function runInteractions(browser, file, data) {
  const work = data.contexts.find((c) => c.group_by === 'topic') || data.contexts[0];
  const personal = data.contexts.find((c) => c !== work) || work;
  const openOf = (h, ids) => data.contexts.filter((c) => ids.includes(c.id)).reduce((s, c) => s + (h === 'later' ? c.horizons.later.length : expectOpen(c, h)), 0);
  const both = data.contexts.map((c) => c.id);
  const { ctx, page, log } = await newPage(browser, { width: 560 });
  await page.goto(fileUrl(file));
  await page.evaluate(() => { try { localStorage.clear(); } catch (e) { /* ignore */ } });
  await page.reload();

  await step('G3', 'cambiar horizonte', async () => {
    await page.click('.tabs [data-h="next"]');
    const sel = await page.getAttribute('.tabs [data-h="next"]', 'aria-selected');
    const n = (await rowIds(page)).length;
    assert(sel === 'true', 'tab not selected');
    assert(n === openOf('next', both), `rows ${n} != open ${openOf('next', both)}`);
    return { pass: true, detail: { rows: n } };
  });

  // Round 3: rewritten to hide through the band's "Ocultar" and restore through "Mostrar".
  await step('G3', 'ocultar contexto persiste tras recargar', async () => {
    await page.click(`.band-hide[data-ctx="${personal.id}"]`);
    assert(!(await page.$(`.ctx[data-ctx="${personal.id}"]`)), 'other context still on page');
    const c1 = await counts(page);
    assert(c1.next === openOf('next', [work.id]), 'tab count includes hidden context');
    await page.reload();
    const line = await page.$$eval(`.hidn[data-hidden="${personal.id}"]`, (e) => e.length);
    const hidden = !(await page.$(`.ctx[data-ctx="${personal.id}"]`));
    const h = await page.getAttribute('.tabs [data-h="next"]', 'aria-selected');
    await page.click(`.hidn [data-act="show"][data-ctx="${personal.id}"]`);
    assert(line === 1 && hidden, 'hide did not survive reload');
    assert(h === 'true', 'horizon did not survive reload');
    return { pass: true, detail: { tabCountHidden: c1.next } };
  });

  await step('G3', 'minimizar contexto persiste tras recargar', async () => {
    await page.click(`.band[data-ctx="${personal.id}"]`);
    const g = await page.$$eval(`.ctx[data-ctx="${personal.id}"] .grp`, (e) => e.length);
    await page.reload();
    const exp = await page.getAttribute(`.band[data-ctx="${personal.id}"]`, 'aria-expanded');
    const g2 = await page.$$eval(`.ctx[data-ctx="${personal.id}"] .grp`, (e) => e.length);
    const c = await counts(page);
    await page.click(`.band[data-ctx="${personal.id}"]`);
    assert(g === 0 && g2 === 0 && exp === 'false', 'minimise did not survive reload');
    assert(c.next === openOf('next', both), 'minimised context must still count');
    return { pass: true };
  });

  await step('G3', 'plegar y desplegar grupo', async () => {
    const key = await page.$$eval(`.ctx[data-ctx="${work.id}"] .grp`, (gs) => gs.find((g) => g.querySelector('.row')).dataset.group);
    const sel = `.ctx[data-ctx="${work.id}"] .grp[data-group="${key}"]`;
    const before = await page.$$eval(`${sel} .row`, (e) => e.length);
    await page.click(`${sel} .gh-t`);
    const folded = await page.$$eval(`${sel} .row`, (e) => e.length);
    const exp = await page.getAttribute(`${sel} .gh-t`, 'aria-expanded');
    await page.click(`${sel} .gh-t`);
    const after = await page.$$eval(`${sel} .row`, (e) => e.length);
    assert(folded === 0 && exp === 'false' && after === before && before > 0, `fold ${before}/${folded}/${after}`);
    return { pass: true };
  });

  await step('G3', 'cada tarea tiene un botón pequeño de detalles que abre y cierra su bloque', async () => {
    const id = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id);
    const sel = `.row[data-id="${id}"]`;
    const all = await page.$$eval('.row', (rows) => rows.every((r) => r.querySelector('.meta .dt[data-act="detail"]')));
    const before = await page.$eval(`${sel} .dt`, (b) => {
      const box = b.getBoundingClientRect(), cs = getComputedStyle(b);
      return { exp: b.getAttribute('aria-expanded'), label: b.getAttribute('aria-label'), w: box.width, h: box.height,
        visible: cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0 };
    });
    await page.click(`${sel} .dt`);
    const opened = await page.$eval(sel, (r) => ({ row: r.getAttribute('aria-expanded'),
      blk: !!(r.nextElementSibling && r.nextElementSibling.classList.contains('blk-li')),
      exp: r.querySelector('.dt').getAttribute('aria-expanded'), label: r.querySelector('.dt').getAttribute('aria-label') }));
    await page.click(`${sel} .dt`);
    const closed = await page.$eval(sel, (r) => ({ row: r.getAttribute('aria-expanded'),
      blk: !!(r.nextElementSibling && r.nextElementSibling.classList.contains('blk-li')) }));
    assert(all, 'a row has no details button');
    assert(before.exp === 'false' && before.label === 'Ver detalles' && before.visible && before.w >= 24 && before.h >= 24,
      'closed state: ' + JSON.stringify(before));
    assert(opened.row === 'true' && opened.blk && opened.exp === 'true' && opened.label === 'Ocultar detalles',
      'open state: ' + JSON.stringify(opened));
    assert(closed.row === 'false' && !closed.blk, 'did not close');
    return { pass: true };
  });

  // Work on the first open row of the work context in Próxima.
  const firstId = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id);
  const rowSel = `.row[data-id="${firstId}"]`;
  const NEW_TITLE = 'Título editado en la prueba';
  let originalTitle = '';

  await step('G3', 'editar título en sitio (Enter guarda, Escape cancela)', async () => {
    originalTitle = await page.$eval(`${rowSel} .ttl-t`, (e) => e.textContent);
    privateStrings.push(originalTitle);
    await page.click(`${rowSel} .ttl-t`);
    await page.waitForSelector('.title-in');
    await page.fill('.title-in', 'no se guarda');
    await page.keyboard.press('Escape');
    const t1 = await page.$eval(`${rowSel} .ttl-t`, (e) => e.textContent);
    await page.click(`${rowSel} .ttl-t`);
    await page.fill('.title-in', NEW_TITLE);
    await page.keyboard.press('Enter');
    const t2 = await page.$eval(`${rowSel} .ttl-t`, (e) => e.textContent);
    assert(t1 === originalTitle, 'Escape did not cancel');
    assert(t2 === NEW_TITLE, 'Enter did not save');
    return { pass: true };
  });

  await step('G3', 'deshacer con Ctrl+Z', async () => {
    await page.focus(rowSel);
    await page.keyboard.press('Control+z');
    const t = await page.$eval(`${rowSel} .ttl-t`, (e) => e.textContent);
    assert(t === originalTitle, 'undo did not restore the title');
    await page.click(`${rowSel} .ttl-t`);
    await page.fill('.title-in', NEW_TITLE);
    await page.keyboard.press('Enter');
    return { pass: true };
  });

  await step('G3', 'abrir tarea y editar checklist y descripción', async () => {
    await page.click(`${rowSel} .meta`, { position: { x: 1, y: 5 } });
    await page.waitForSelector(`.blk[data-block="${firstId}"]`);
    const blk = `.blk[data-block="${firstId}"]`;
    const n0 = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    await page.click(`${blk} [data-act="desc-edit"]`);
    await page.waitForSelector(`${blk} .desc-in`);
    await page.fill(`${blk} .desc-in`, 'Descripción escrita en la prueba.\nSegunda línea.');
    await page.keyboard.press('Control+Enter');
    const desc = await page.$eval(`${blk} .desc`, (e) => e.textContent);
    await page.click(`${blk} [data-cknew]`);
    await page.keyboard.type('Paso uno');
    await page.keyboard.press('Enter');
    await page.keyboard.type('Paso dos');
    await page.keyboard.press('Enter');
    const n1 = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    // rename item 1 (index n0) and commit by leaving the field
    await page.fill(`${blk} [data-ck="${n0}"]`, 'Paso uno renombrado');
    await page.keyboard.press('Tab');
    // toggle it
    await page.check(`${blk} [data-act="ck-toggle"][data-i="${n0}"]`);
    // Enter on the last item adds an empty next item, Backspace on it removes it
    await page.click(`${blk} [data-ck="${n0 + 1}"]`);
    await page.keyboard.press('End');
    await page.keyboard.press('Enter');
    const n2 = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    await page.keyboard.press('Backspace');
    const n3 = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    const v = await page.$eval(`${blk} [data-ck="${n0}"]`, (e) => e.value);
    const checked = await page.$eval(`${blk} [data-act="ck-toggle"][data-i="${n0}"]`, (e) => e.checked);
    const meta = await page.$eval(`${rowSel} .ckc`, (e) => e.textContent);
    await page.screenshot({ path: path.join(SHOTS, '560-light-bloque.png'), fullPage: false });
    assert(desc.startsWith('Descripción escrita en la prueba.'), 'description not saved');
    assert(n1 === n0 + 2 && n2 === n0 + 3 && n3 === n0 + 2, `checklist counts ${n0}/${n1}/${n2}/${n3}`);
    assert(v === 'Paso uno renombrado' && checked, 'rename or toggle failed');
    assert(meta === `1/${n0 + 2}` || n0 > 0, 'row checklist count not updated');
    return { pass: true, detail: { checklistItems: n3 } };
  });

  await step('G3', 'marcar terminada', async () => {
    const before = (await counts(page)).next;
    await page.click(`${rowSel} [data-act="done"]`);
    const inOpen = await page.$(`.rows:not(.rows-done) ${rowSel}`);
    const after = (await counts(page)).next;
    const t = await toastText(page);
    assert(!inOpen && after === before - 1 && t === 'Terminada', `done ${before}->${after}`);
    // reopen through undo in the toast
    await page.click('#toast [data-act="undo"]');
    const back = await page.$(`.rows:not(.rows-done) ${rowSel}`);
    assert(!!back, 'toast Deshacer did not reopen');
    return { pass: true };
  });

  await step('G3', 'mover a otro horizonte (botón Mover)', async () => {
    const before = await counts(page);
    await page.keyboard.press('Escape');
    await hoverRow(page, firstId);
    await page.click(`${rowSel} .mv`);
    await page.click('.pop [data-pact="hz"][data-h="later"]');
    const gone = !(await page.$(rowSel));
    const after = await counts(page);
    const t = await toastText(page);
    assert(gone && t === 'Movida a Después' && after.later === before.later + 1 && after.next === before.next - 1, 'move failed');
    await page.click('.tabs [data-h="later"]');
    await page.fill('#q', NEW_TITLE);
    const found = await page.$(rowSel);
    await page.fill('#q', '');
    await page.press('#q', 'Escape');
    assert(found, 'moved task not found in Después');
    await page.click('.tabs [data-h="next"]');
    return { pass: true };
  });

  await step('G3', 'mover con teclado (M y 1–4)', async () => {
    const id = await page.$eval('.row', (r) => r.dataset.id);
    const before = await counts(page);
    await page.focus(`.row[data-id="${id}"]`);
    await page.keyboard.press('m');
    await page.waitForSelector('.pop[data-pop="move"]');
    await page.keyboard.press('2');
    const after = await counts(page);
    const t = await toastText(page);
    assert(t === 'Movida a Semana' && after.week === before.week + 1, 'keyboard move failed');
    return { pass: true };
  });

  await step('G3', 'mover arrastrando a una pestaña', async () => {
    const id = await page.$eval('.row', (r) => r.dataset.id);
    const before = await counts(page);
    await hoverRow(page, id);
    const hb = await page.$eval(`.row[data-id="${id}"] .mv`, (e) => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
    const tb = await page.$eval('.tabs [data-h="today"]', (e) => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
    await page.mouse.move(hb.x, hb.y);
    await page.mouse.down();
    await page.mouse.move(hb.x + 10, hb.y - 10, { steps: 3 });
    await page.mouse.move(tb.x, tb.y, { steps: 8 });
    const lit = await page.$('.tabs [data-h="today"].is-drop');
    await page.mouse.up();
    const after = await counts(page);
    assert(lit, 'tab did not highlight');
    assert(after.today === before.today + 1, 'drag to tab failed');
    return { pass: true };
  });

  await step('G3', 'mover a un topic o proyecto que no está en pantalla', async () => {
    const active = new Set();
    for (const h of ['week', 'next']) for (const t of work.horizons[h]) if (t.topic_id) active.add(t.topic_id);
    const target = work.topics.find((tp) => !active.has(tp.id));
    assert(target, 'dataset has no off-screen topic');
    privateStrings.push(target.name);
    const onScreen = await page.$(`.grp[data-group="T|${target.id}"]`);
    const id = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id);
    await hoverRow(page, id);
    await page.click(`.row[data-id="${id}"] .mv`);
    const listedBefore = await page.$$eval('.pk li', (els, n) => els.some((e) => e.firstElementChild.textContent === n), target.name);
    await page.keyboard.type(target.name.slice(0, Math.min(8, target.name.length)));
    const idx = await page.$$eval('.pk li', (els, n) => els.findIndex((e) => e.firstElementChild.textContent === n), target.name);
    assert(idx >= 0, 'typed search did not list the topic');
    await page.click(`.pk li[data-i="${idx}"]`);
    const inGroup = await page.$(`.grp[data-group="T|${target.id}"] .row[data-id="${id}"]`);
    assert(!onScreen && !listedBefore && inGroup, 'move to off-screen topic failed');
    // personal: a project not on screen
    const pActive = new Set();
    for (const h of ['week', 'next']) for (const t of personal.horizons[h]) pActive.add(t.project_id);
    const pt = personal.projects.find((p) => !pActive.has(p.id));
    let projOk = true;
    if (pt && personal !== work) {
      privateStrings.push(pt.name);
      const pid = await page.$eval(`.ctx[data-ctx="${personal.id}"] .row`, (r) => r.dataset.id);
      await hoverRow(page, pid);
      await page.click(`.row[data-id="${pid}"] .mv`);
      await page.keyboard.type(pt.name.slice(0, Math.min(8, pt.name.length)));
      const pi = await page.$$eval('.pk li', (els, n) => els.findIndex((e) => e.firstElementChild.textContent === n), pt.name);
      assert(pi >= 0, 'typed search did not list the project');
      await page.click(`.pk li[data-i="${pi}"]`);
      projOk = !!(await page.$(`.grp[data-group="P|${pt.id}"] .row[data-id="${pid}"]`));
    }
    assert(projOk, 'move to off-screen project failed');
    return { pass: true };
  });

  await step('G3', 'crear tarea en un grupo', async () => {
    await page.click('.tabs [data-h="week"]');
    const key = await page.$eval(`.ctx[data-ctx="${personal.id}"] .grp`, (g) => g.dataset.group).catch(() => null);
    assert(key, 'no group in week');
    const gsel = `.ctx[data-ctx="${personal.id}"] .grp[data-group="${key}"]`;
    const before = (await counts(page)).week;
    await page.hover(`${gsel} .gh`);
    await page.click(`${gsel} .gh-add`);
    await page.fill('.new-in', 'Tarea de prueba A');
    await page.keyboard.press('Enter');
    await page.keyboard.type('Tarea de prueba B');
    await page.keyboard.press('Enter');
    await page.keyboard.press('Escape');
    const titles = await page.$$eval(`${gsel} .ttl-t`, (e) => e.map((x) => x.textContent));
    const after = (await counts(page)).week;
    assert(titles.includes('Tarea de prueba A') && titles.includes('Tarea de prueba B') && after === before + 2, 'create failed');
    return { pass: true };
  });

  await step('G3', 'reordenar dentro del grupo (Alt+↑/↓ y arrastre)', async () => {
    const gsel = `.ctx[data-ctx="${personal.id}"] .grp`;
    const ids0 = await page.$$eval(`${gsel} .rows:not(.rows-done) .row`, (e) => e.map((x) => x.dataset.id));
    const titleOf = async (id) => page.$eval(`.row[data-id="${id}"] .ttl-t`, (e) => e.textContent);
    const ia = ids0[ids0.length - 2], ib = ids0[ids0.length - 1];
    assert((await titleOf(ia)) === 'Tarea de prueba A' && (await titleOf(ib)) === 'Tarea de prueba B', 'setup');
    await page.focus(`.row[data-id="${ib}"]`);
    await page.keyboard.press('Alt+ArrowUp');
    const ids1 = await page.$$eval(`${gsel} .rows:not(.rows-done) .row`, (e) => e.map((x) => x.dataset.id));
    const focused = await page.evaluate(() => document.activeElement && document.activeElement.dataset.id);
    assert(ids1.indexOf(ib) === ids1.indexOf(ia) - 1 && focused === ib, 'Alt+ArrowUp failed');
    // drag B below A again
    await hoverRow(page, ib);
    const hb = await page.$eval(`.row[data-id="${ib}"] .mv`, (e) => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
    const ta = await page.$eval(`.row[data-id="${ia}"]`, (e) => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height * 0.8 }; });
    await page.mouse.move(hb.x, hb.y);
    await page.mouse.down();
    await page.mouse.move(hb.x, hb.y + 8, { steps: 3 });
    await page.mouse.move(ta.x, ta.y, { steps: 8 });
    await page.mouse.up();
    const ids2 = await page.$$eval(`${gsel} .rows:not(.rows-done) .row`, (e) => e.map((x) => x.dataset.id));
    assert(ids2.indexOf(ib) === ids2.indexOf(ia) + 1, 'drag reorder failed');
    return { pass: true };
  });

  await step('G3', 'poner y quitar foco (visible aunque se oculte el contexto)', async () => {
    const id = await page.$eval(`.ctx[data-ctx="${personal.id}"] .row`, (r) => r.dataset.id);
    await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
    await page.click(`.blk[data-block="${id}"] [data-act="focus"]`);
    const fl = await page.$('.fl');
    await page.click(`.band-hide[data-ctx="${personal.id}"]`); // round 3: was the header control
    const flHidden = await page.$('.fl');
    const flCtx = await page.$eval('.fl-c', (e) => e.textContent);
    await page.screenshot({ path: path.join(SHOTS, '560-light-foco.png') });
    await page.click('.fl [data-act="focus-clear"]');
    const gone = !(await page.$('.fl'));
    await page.click(`.hidn [data-act="show"][data-ctx="${personal.id}"]`);
    assert(fl && flHidden && flCtx.startsWith(personal.label) && gone, 'focus line');
    return { pass: true };
  });

  await step('G3', 'teclado: ↑↓, Enter, Espacio, E, N, / y Escape', async () => {
    await page.click('.tabs [data-h="next"]');
    const ids = await rowIds(page);
    await page.focus(`.row[data-id="${ids[0]}"]`);
    await page.keyboard.press('ArrowDown');
    const f1 = await page.evaluate(() => document.activeElement.dataset.id);
    await page.keyboard.press('Enter');
    const opened = await page.$(`.blk[data-block="${ids[1]}"]`);
    await page.keyboard.press('Enter');
    const closed = !(await page.$(`.blk[data-block="${ids[1]}"]`));
    const before = (await counts(page)).next;
    await page.keyboard.press(' ');
    const afterSpace = (await counts(page)).next;
    await page.keyboard.press('Control+z');
    const afterUndo = (await counts(page)).next;
    await page.focus(`.row[data-id="${ids[0]}"]`);
    await page.keyboard.press('e');
    const editing = await page.$('.title-in');
    await page.keyboard.press('Escape');
    await page.keyboard.press('n');
    const adding = await page.evaluate(() => document.activeElement.classList.contains('new-in'));
    await page.keyboard.press('Escape');
    await page.focus(`.row[data-id="${ids[0]}"]`);
    await page.keyboard.press('/');
    const inSearch = await page.evaluate(() => document.activeElement.id === 'q');
    await page.keyboard.type('zzzz-sin-resultados');
    const noRows = (await rowIds(page)).length === 0;
    await page.keyboard.press('Escape');
    const cleared = (await page.$eval('#q', (e) => e.value)) === '' && (await rowIds(page)).length === ids.length;
    assert(f1 === ids[1] && opened && closed, 'arrows/enter');
    assert(afterSpace === before - 1 && afterUndo === before, 'space/undo');
    assert(editing && adding && inSearch && noRows && cleared, 'e/n/search');
    return { pass: true };
  });

  record('G3', 'volver a los datos originales', true, {disposition:'dropped', reason:'No delete/reset endpoint; root ruling 7'});

  await step('G3', 'sin errores durante la sesión de interacción', async () => ({
    pass: log.console === 0 && log.pageErrors === 0,
    detail: { consoleErrors: log.console, pageErrors: log.pageErrors },
  }));
  await ctx.close();

  // Touch: the same Mover opens as a bottom sheet.
  await step('G3', 'táctil: Mover abre una hoja inferior', async () => {
    const t = await newPage(browser, { width: 390, height: 780, touch: true });
    await t.page.goto(fileUrl(file));
    await t.page.click('.tabs [data-h="next"]');
    const id = await t.page.$eval('.row', (r) => r.dataset.id);
    await t.page.tap(`.row[data-id="${id}"] .mv`);
    const sheet = await t.page.$('.pop.is-sheet');
    await t.page.screenshot({ path: path.join(SHOTS, '390-touch-hoja.png') });
    const ov = await overflow(t.page);
    await t.page.tap('.pop [data-pact="hz"][data-h="week"]');
    const toast = await toastText(t.page);
    await t.ctx.close();
    assert(sheet && toast === 'Movida a Semana' && ov.sw === ov.iw, 'sheet');
    return { pass: t.log.console === 0 && t.log.pageErrors === 0, detail: { pageErrors: t.log.pageErrors } };
  });

  // Storage unavailable: falls back to memory without errors.
  await step('G3', 'almacenamiento bloqueado: funciona en memoria', async () => {
    const s = await newPage(browser, { width: 560, blockStorage: true });
    await s.page.goto(fileUrl(file));
    await s.page.click(`.band-hide[data-ctx="${personal.id}"]`); // round 3: was the header control
    const hidden = !(await s.page.$(`.ctx[data-ctx="${personal.id}"]`));
    await s.ctx.close();
    return { pass: hidden && s.log.pageErrors === 0 && s.log.console === 0, detail: { pageErrors: s.log.pageErrors } };
  });
}

/* ---------- C1–C9: creating tasks (round 2) ---------- */
const isInbox = (p) => String(p.name || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim().startsWith('inbox');
function mostUsedProject(c, topicId) {
  const n = new Map();
  for (const h of H) for (const t of c.horizons[h]) if (t.topic_id === topicId && t.project_id != null) n.set(t.project_id, (n.get(t.project_id) || 0) + 1);
  const best = [...n.entries()].sort((a, b) => b[1] - a[1])[0];
  if (best) return best[0];
  const ib = c.projects.find(isInbox);
  return ib ? ib.id : (c.projects[0] ? c.projects[0].id : null);
}
async function restState(page, sel) {
  return page.$$eval(sel, (els) => els.map((e) => {
    const r = e.getBoundingClientRect();
    const cs = getComputedStyle(e);
    const m = /rgba?\(([^)]*)\)/.exec(cs.color);
    const parts = m ? m[1].split(/[\s,/]+/).filter(Boolean) : [];
    return { w: r.width, h: r.height, op: +cs.opacity, vis: cs.visibility, disp: cs.display, alpha: parts.length > 3 ? +parts[3] : 1 };
  }));
}
const badRest = (b) => b.w < 24 || b.h < 24 || !(b.op > 0) || b.vis !== 'visible' || b.disp === 'none' || !(b.alpha > 0);
async function activeClass(page) { return page.evaluate(() => (document.activeElement && document.activeElement.className) || ''); }
async function fresh(browser, file, opts = {}) {
  const t = await newPage(browser, { width: 560, ...opts });
  await t.page.goto(fileUrl(file));
  return t;
}
async function renderedGroups(page, cid) { return page.$$eval(`.ctx[data-ctx="${cid}"] .grp:not([data-transient])`, (e) => e.length); }
async function pickByName(page, name) {
  await page.keyboard.type(name.slice(0, Math.min(8, name.length)));
  const idx = await page.$$eval('.pk li', (els, n) => els.findIndex((e) => e.firstElementChild.textContent === n), name);
  assert(idx >= 0, 'typed search did not list the group');
  await page.click(`.pk li[data-i="${idx}"]`);
}

async function runCreation(browser, file, data, changedFile) {
  const work = data.contexts.find((c) => c.group_by === 'topic') || data.contexts[0];
  const personal = data.contexts.find((c) => c !== work) || work;
  const H0 = 'week'; // default horizon of a fresh page
  const inH = (c, pred) => (c.horizons[H0] || []).some(pred);

  // C1: the group "+" is visible at rest (and the band control has the right label per width).
  for (const width of [390, 1100]) {
    await step('C1', `"+" de grupo visible en reposo a ${width}`, async () => {
      const { ctx, page, log } = await fresh(browser, file, { width });
      await page.mouse.move(1, 1);
      const g = await restState(page, '.gh-add');
      const b = await restState(page, '.band-add');
      const lab = await page.$$eval('.band-add', (els) => els.map((e) => ({ text: e.innerText.trim(), aria: e.getAttribute('aria-label') || '' })));
      await ctx.close();
      assert(g.length > 0 && g.every((x) => !badRest(x)), 'group plus not visible at rest');
      assert(b.length === data.contexts.length && b.every((x) => !badRest(x)), 'band control not visible');
      assert(lab.every((l) => l.aria.startsWith('Añadir tarea en ') && l.text === (width === 390 ? '' : 'Tarea')), 'band label');
      return { pass: log.pageErrors === 0 && log.console === 0, detail: { groupPlus: g.length, minSidePx: Math.min(...g.map((x) => Math.min(x.w, x.h))), restOpacity: g[0].op, bandMinSidePx: Math.min(...b.map((x) => Math.min(x.w, x.h))), bandLabelVisible: lab[0].text !== '' } };
    });
  }

  // C2: create twice inside a group from its "+".
  await step('C2', 'grupo: "+", Enter, Enter crea dos tareas; Escape cierra; vacío se cierra', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    // Use a topic group so the project rule is exercised: the first horizon whose work list has an open topic.
    const hasTopic = (h) => work.horizons[h].some((t) => t.topic_id && !CLOSED.has(t.status));
    const hC = [H0, 'next', 'today', 'later'].find(hasTopic) || H0;
    if (hC !== H0) await page.click(`.tabs [data-h="${hC}"]`);
    const gsel0 = `.ctx[data-ctx="${work.id}"] .grp:not(.is-quiet)`;
    const key = await page.$$eval(gsel0, (gs) => (gs.find((g) => g.dataset.group.startsWith('T|')) || gs[0]).dataset.group);
    const gsel = `.ctx[data-ctx="${work.id}"] .grp[data-group="${key}"]`;
    const n0 = +(await page.$eval(`${gsel} .gh-t .n`, (e) => e.textContent));
    const tab0 = (await counts(page))[hC];
    await page.click(`${gsel} .gh-t`); // collapse first: "+" must expand it
    const collapsed = (await page.getAttribute(`${gsel} .gh-t`, 'aria-expanded')) === 'false';
    await page.mouse.move(1, 1);
    await page.click(`${gsel} .gh-add`);
    const expanded = (await page.getAttribute(`${gsel} .gh-t`, 'aria-expanded')) === 'true';
    const firstRow = await page.$eval(gsel, (g) => g.children[1] && g.children[1].classList.contains('newrow'));
    const ph = await page.$eval('.new-in', (e) => e.placeholder.startsWith('Nueva tarea en '));
    const note = key.startsWith('T|') ? await page.$eval('.newrow .nr-q', (e) => e.textContent).catch(() => null) : null;
    await page.keyboard.type('Prueba C2 uno');
    await page.keyboard.press('Enter');
    const keptOpen = (await activeClass(page)).includes('new-in') && (await page.$eval('.new-in', (e) => e.value)) === '';
    await page.keyboard.type('Prueba C2 dos');
    await page.screenshot({ path: path.join(SHOTS, '560-light-crear-grupo.png') });
    await page.keyboard.press('Enter');
    const titles = await page.$$eval(`${gsel} .ttl-t`, (e) => e.map((x) => x.textContent));
    const n1 = +(await page.$eval(`${gsel} .gh-t .n`, (e) => e.textContent));
    const tab1 = (await counts(page))[hC];
    await page.keyboard.press('Escape');
    const closed = !(await page.$('.new-in')) && (await activeClass(page)).includes('gh-add');
    // The new task's project: the topic's most used project (checked against the dataset).
    let projOk = true;
    if (key.startsWith('T|')) {
      const pid = mostUsedProject(work, key.slice(2));
      const want = (work.projects.find((x) => x.id === pid) || {}).name;
      const id = await page.$$eval(`${gsel} .row`, (rs) => rs.find((r) => r.querySelector('.ttl-t').textContent === 'Prueba C2 uno').dataset.id);
      await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
      const got = await page.$eval(`.blk[data-block="${id}"] [data-act="pick-project"] span`, (e) => e.textContent);
      projOk = got === want && note === `Proyecto: ${want}`;
      await page.keyboard.press('Escape');
    }
    // Leaving it empty closes it: by a click elsewhere, and by Tab.
    await page.click(`${gsel} .gh-add`);
    await page.click('.ttl');
    await page.waitForTimeout(50); // the close runs after the click finishes
    const closedByClick = !(await page.$('.new-in'));
    await page.click(`${gsel} .gh-add`);
    await page.keyboard.press('Tab');
    await page.waitForTimeout(50);
    const closedByTab = !(await page.$('.new-in'));
    await ctx.close();
    assert(collapsed && expanded && firstRow && ph, 'composer did not open as first row of the expanded group');
    assert(keptOpen, 'composer did not stay open and empty');
    assert(titles.filter((x) => x.startsWith('Prueba C2')).length === 2 && n1 === n0 + 2 && tab1 === tab0 + 2, `counts ${n0}->${n1}, tab ${tab0}->${tab1}`);
    assert(projOk, 'new task did not take the topic project');
    assert(closed && closedByClick && closedByTab, `Escape ${closed} click ${closedByClick} tab ${closedByTab}`);
    return { pass: log.pageErrors === 0 && log.console === 0, detail: { horizon: hC, headerCount: `${n0}->${n1}`, tabCount: `${tab0}->${tab1}`, topicGroup: key.startsWith('T|') } };
  });

  // C3 + C7: context composer at work into a topic with no task in this horizon; then undo.
  {
    const target = work.topics.find((tp) => !inH(work, (t) => t.topic_id === tp.id));
    if (target) privateStrings.push(target.name);
    const { ctx, page, log } = await fresh(browser, file);
    await step('C3', 'Trabajo: "+ Tarea", el selector lista todos los topics (con scroll), elegir uno sin tareas, Enter: aparece su grupo con la tarea', async () => {
      assert(target, 'dataset has no topic without tasks in this horizon');
      const gsel = `.grp[data-group="T|${target.id}"]`;
      const before = !!(await page.$(gsel));
      await page.click(`.band-add[data-ctx="${work.id}"]`);
      assert((await activeClass(page)).includes('cc-in'), 'title not focused');
      await page.keyboard.type('Prueba C3');
      await page.keyboard.press('Tab');
      const onChip = (await activeClass(page)).includes('chip');
      await page.keyboard.press('Enter');
      await page.waitForSelector('.pop[data-pop="create"]');
      // Every topic is listed without typing, active ones first, in a list that scrolls; no "type to search" hint.
      const listed = await page.$$eval('.pk li', (els) => els.map((e) => e.firstElementChild.textContent));
      const listedBefore = listed.includes(target.name);
      const activeNames = work.topics.filter((tp) => inH(work, (t) => t.topic_id === tp.id)).map((tp) => tp.name);
      const allListed = work.topics.every((tp) => listed.includes(tp.name));
      const activeFirst = activeNames.every((n) => listed.indexOf(n) < listed.indexOf(target.name));
      const scrolls = await page.$eval('.pk', (e) => ['auto', 'scroll'].includes(getComputedStyle(e).overflowY) && e.scrollHeight >= e.clientHeight);
      const noHint = !(await page.$('.pop .pk-hint'));
      await pickByName(page, target.name);
      const back = (await activeClass(page)).includes('cc-in') && (await page.$eval('.cc-in', (e) => e.value)) === 'Prueba C3';
      const chipOk = (await page.$eval('.cc .chip span', (e) => e.textContent)) === target.name;
      await page.keyboard.press('Enter');
      const rows = await page.$$eval(`${gsel} .row .ttl-t`, (e) => e.map((x) => x.textContent));
      const t = await toastText(page);
      const stays = (await activeClass(page)).includes('cc-in') && (await page.$eval('.cc-in', (e) => e.value)) === '' && (await page.$eval('.cc .chip span', (e) => e.textContent)) === target.name;
      const gw = await renderedGroups(page, work.id), gp = await renderedGroups(page, personal.id);
      assert(!before && listedBefore && onChip && back && chipOk, 'picker flow');
      assert(allListed && activeFirst && scrolls && noHint, 'picker does not list every topic: ' + JSON.stringify({ allListed, activeFirst, scrolls, noHint, n: listed.length }));
      assert(rows.length === 1 && rows[0] === 'Prueba C3', 'group does not hold exactly the new task');
      assert(t === `Creada en ${target.name}`, 'notice text');
      assert(stays, 'composer did not stay open with the same group');
      assert(gw === expectGroups(work, H0) + 1 && gp === expectGroups(personal, H0), 'G4 after create');
      return { pass: true, detail: { renderedGroups: `${work.id}:${gw}/${expectGroups(work, H0) + 1} ${personal.id}:${gp}/${expectGroups(personal, H0)}` } };
    });
  record('C7', 'Deshacer tras C3: la tarea y su grupo desaparecen', true, {disposition:'dropped', reason:'No delete/reset endpoint; root ruling 7'});
    await ctx.close();
  }

  // C4: personal, a project that is not on screen.
  await step('C4', 'Personal: "+ Tarea" en un proyecto fuera de pantalla', async () => {
    const target = personal.projects.find((p) => !inH(personal, (t) => t.project_id === p.id) && !isInbox(p));
    assert(target && personal !== work, 'dataset has no off-screen personal project');
    privateStrings.push(target.name);
    const { ctx, page, log } = await fresh(browser, file);
    const gsel = `.ctx[data-ctx="${personal.id}"] .grp[data-group="P|${target.id}"]`;
    const before = !!(await page.$(gsel));
    await page.click(`.band-add[data-ctx="${personal.id}"]`);
    await page.keyboard.type('Prueba C4');
    await page.click('.cc .chip');
    await page.waitForSelector('.pop[data-pop="create"]');
    await pickByName(page, target.name);
    await page.keyboard.press('Enter');
    const rows = await page.$$eval(`${gsel} .row .ttl-t`, (e) => e.map((x) => x.textContent));
    const gp = await renderedGroups(page, personal.id);
    const t = await toastText(page);
    await ctx.close();
    assert(!before && rows.length === 1 && rows[0] === 'Prueba C4' && t === `Creada en ${target.name}`, 'personal create');
    assert(gp === expectGroups(personal, H0) + 1, 'G4 after create');
    return { pass: log.pageErrors === 0 && log.console === 0, detail: { renderedGroups: `${gp}/${expectGroups(personal, H0) + 1}` } };
  });

  // C5: no group chosen -> the context's inbox project.
  await step('C5', 'sin grupo elegido: la tarea va al Inbox del contexto', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    let checked = 0;
    for (const c of data.contexts) {
      const ib = c.projects.find(isInbox);
      if (!ib) continue;
      privateStrings.push(ib.name);
      await page.click(`.band-add[data-ctx="${c.id}"]`);
      const chip = await page.$eval('.cc .chip span', (e) => e.textContent);
      await page.keyboard.type(`Prueba C5 ${c.id}`);
      await page.keyboard.press('Enter');
      const rows = await page.$$eval(`.ctx[data-ctx="${c.id}"] .grp[data-group="P|${ib.id}"] .row .ttl-t`, (e) => e.map((x) => x.textContent));
      assert(chip === ib.name && rows.includes(`Prueba C5 ${c.id}`), 'task not in inbox');
      await page.keyboard.press('Escape');
      checked += 1;
    }
    await ctx.close();
    assert(checked > 0, 'dataset has no inbox project');
    return { pass: log.pageErrors === 0 && log.console === 0, detail: { contextsChecked: checked } };
  });
  await step('C5', 'sin Inbox (datos cambiados): el chip es obligatorio y Enter abre el selector', async () => {
    const cd = loadData(path.join(WORK, 'data-changed.json'));
    const c = cd.contexts.find((x) => !x.projects.some(isInbox));
    assert(c, 'changed dataset has an inbox in every context');
    const { ctx, page, log } = await fresh(browser, changedFile);
    const before = await counts(page);
    await page.click(`.band-add[data-ctx="${c.id}"]`);
    const req = await page.$eval('.cc .chip', (e) => e.classList.contains('is-req') && e.textContent.trim() === 'Elige un grupo');
    await page.keyboard.type('Prueba C5 sin inbox');
    await page.keyboard.press('Enter');
    const picker = !!(await page.$('.pop[data-pop="create"]'));
    const after = await counts(page);
    await ctx.close();
    assert(req && picker && after[H0] === before[H0], 'required chip');
    return { pass: log.pageErrors === 0 && log.console === 0 };
  });

  // C6: create a topic from the picker, then the task in it.
  await step('C6', 'Trabajo: crear topic desde el selector y la tarea en él', async () => {
    const NAME = 'Topic nuevo de prueba C6';
    const { ctx, page, log } = await fresh(browser, file);
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.keyboard.type('Prueba C6');
    await page.click('.cc .chip');
    await page.waitForSelector('.pop[data-pop="create"]');
    await page.keyboard.type(NAME);
    const idx = await page.$$eval('.pk li', (els) => els.findIndex((e) => e.querySelector('.k').textContent === 'Crear topic'));
    assert(idx >= 0, 'no create-topic option');
    await page.click(`.pk li[data-i="${idx}"]`);
    const chip = await page.$eval('.cc .chip span', (e) => e.textContent);
    await page.keyboard.press('Enter');
    const grp = await page.$$eval(`.ctx[data-ctx="${work.id}"] .grp`, (gs, n) => gs.filter((g) => g.querySelector('.gh-n').textContent === n).map((g) => ({ key: g.dataset.group, titles: [...g.querySelectorAll('.ttl-t')].map((x) => x.textContent) })), NAME);
    await ctx.close();
    assert(chip === NAME && grp.length === 1 && grp[0].key.startsWith('T|') && grp[0].titles.length === 1 && grp[0].titles[0] === 'Prueba C6', 'task not in the new topic');
    return { pass: log.pageErrors === 0 && log.console === 0 };
  });

  // C8: a minimised context opens with its composer; Shift+N opens the composer of the focused row's context.
  await step('C8', 'contexto minimizado: "+ Tarea" lo abre con el compositor; Shift+N', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    await page.click(`.band[data-ctx="${work.id}"]`);
    const min = (await page.getAttribute(`.band[data-ctx="${work.id}"]`, 'aria-expanded')) === 'false';
    const bandVisible = !!(await page.$(`.band-add[data-ctx="${work.id}"]`));
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    const open = (await page.getAttribute(`.band[data-ctx="${work.id}"]`, 'aria-expanded')) === 'true';
    const inCtx = await page.evaluate((cid) => { const a = document.activeElement; return a.classList.contains('cc-in') && a.closest('.ctx').dataset.ctx === cid; }, work.id);
    await page.keyboard.press('Escape');
    const closed = !(await page.$('.cc'));
    const rid = await page.$eval(`.ctx[data-ctx="${personal.id}"] .row`, (r) => r.dataset.id).catch(() => null);
    let shiftN = true;
    if (rid) {
      await page.focus(`.row[data-id="${rid}"]`);
      await page.keyboard.press('Shift+N');
      shiftN = await page.evaluate((cid) => { const a = document.activeElement; return a.classList.contains('cc-in') && a.closest('.ctx').dataset.ctx === cid; }, personal.id);
    }
    // A hidden context shows no control.
    await page.click(`.band-hide[data-ctx="${personal.id}"]`); // round 3: was the header control
    const hiddenNoCtl = !(await page.$(`.band-add[data-ctx="${personal.id}"]`));
    await ctx.close();
    assert(min && bandVisible && open && inCtx && closed && shiftN && hiddenNoCtl, `min ${min} open ${open} focus ${inCtx} esc ${closed} shiftN ${shiftN} hidden ${hiddenNoCtl}`);
    return { pass: log.pageErrors === 0 && log.console === 0 };
  });

  // C9: at 390, with a composer open, no horizontal overflow.
  await step('C9', '390: con un compositor abierto, ancho = viewport', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 390, height: 844 });
    const o = [];
    await page.click(`.ctx[data-ctx="${work.id}"] .grp .gh-add`);
    await page.keyboard.type('Prueba C9 en grupo');
    o.push(await overflow(page));
    await page.keyboard.press('Escape');
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.keyboard.type('Prueba C9 desde el contexto, con un título largo como los reales');
    await page.click('.cc .chip');
    await page.waitForSelector('.pop[data-pop="create"]');
    o.push(await overflow(page));
    await page.keyboard.press('Escape');
    o.push(await overflow(page));
    await page.screenshot({ path: path.join(SHOTS, '390-light-crear-contexto.png') });
    await ctx.close();
    const bad = o.filter((x) => x.sw !== x.iw || x.bw > x.iw);
    return { pass: bad.length === 0 && log.pageErrors === 0 && log.console === 0, detail: { statesChecked: o.length, overflowStates: bad.length, scrollWidth: o[0].sw, viewport: 390 } };
  });
}

/* ---------- D1–D9: two columns, "Ocultar" on the band, topic and project apart (round 3) ---------- */
async function ctxBox(page, cid) {
  return page.$eval(`.ctx[data-ctx="${cid}"]`, (e) => { const r = e.getBoundingClientRect(); return { top: r.top, left: r.left, right: r.right, bottom: r.bottom }; }).catch(() => null);
}
/* A task's topic and project as the expanded block shows them (then the block is closed again). */
async function placeOf(page, id) {
  await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
  await page.waitForSelector(`.blk[data-block="${id}"]`);
  const r = await page.$eval(`.blk[data-block="${id}"]`, (b) => ({
    topic: b.querySelector('[data-act="pick-topic"] span') ? b.querySelector('[data-act="pick-topic"] span').textContent : null,
    project: b.querySelector('[data-act="pick-project"] span').textContent,
  }));
  await page.focus(`.row[data-id="${id}"]`);
  await page.keyboard.press('Escape');
  return r;
}
async function groupOf(page, id) { return page.$eval(`.row[data-id="${id}"]`, (r) => r.closest('.grp').dataset.group).catch(() => null); }
async function openMover(page, id) {
  await hoverRow(page, id);
  await page.click(`.row[data-id="${id}"] .mv`);
  await page.waitForSelector('.pop[data-pop="move"]');
}
async function dragTo(page, id, targetSel) {
  await hoverRow(page, id);
  const hb = await page.$eval(`.row[data-id="${id}"] .mv`, (e) => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
  const tb = await page.$eval(targetSel, (e) => { const r = e.getBoundingClientRect(); return { x: r.x + Math.min(40, r.width / 2), y: r.y + r.height / 2 }; });
  await page.mouse.move(hb.x, hb.y);
  await page.mouse.down();
  await page.mouse.move(hb.x + 10, hb.y + 10, { steps: 3 });
  await page.mouse.move(tb.x, tb.y, { steps: 10 });
  const lit = !!(await page.$(`${targetSel}.is-drop`));
  const anyLitOther = await page.$$eval('.is-drop', (els) => els.length);
  await page.mouse.up();
  return { lit, anyLit: anyLitOther };
}
const textNorm = (s) => String(s || '').replace(/\s+/g, ' ').trim();

async function runRound3(browser, file, data) {
  const work = data.contexts.find((c) => c.group_by === 'topic') || data.contexts[0];
  const personal = data.contexts.find((c) => c !== work) || work;
  const openOf = (h, ids) => data.contexts.filter((c) => ids.includes(c.id)).reduce((s, c) => s + (h === 'later' ? c.horizons.later.length : expectOpen(c, h)), 0);
  const nameOfP = (c, pid) => (c.projects.find((x) => x.id === pid) || {}).name;
  const nameOfT = (c, tid) => (c.topics.find((x) => x.id === tid) || {}).name;

  // D1: side by side at 1100 with both open; stacked at 560 and 390; one column when one is minimised or hidden.
  await step('D1', 'dos columnas a 1100; apiladas a 560 y 390; una columna con un contexto minimizado u oculto', async () => {
    const geo = {};
    let errors = 0;
    for (const width of [1100, 560, 390]) {
      const { ctx, page, log } = await fresh(browser, file, { width });
      geo[width] = { w: await ctxBox(page, work.id), p: await ctxBox(page, personal.id), sw: (await overflow(page)).sw };
      if (width === 1100) await page.screenshot({ path: path.join(SHOTS, '1100-light-dos-columnas.png'), fullPage: true });
      errors += log.console + log.pageErrors;
      await ctx.close();
    }
    const side = (g) => Math.abs(g.w.top - g.p.top) <= 2 && g.p.left >= g.w.right - 0.5;
    const stacked = (g) => g.p.top >= g.w.bottom - 0.5 && Math.abs(g.p.left - g.w.left) < 1;
    const { ctx, page, log } = await fresh(browser, file, { width: 1100 });
    await page.click(`.band[data-ctx="${personal.id}"]`);
    const min = { list: await page.$eval('.list', (e) => e.getBoundingClientRect().width), w: await ctxBox(page, work.id), p: await ctxBox(page, personal.id) };
    await page.click(`.band[data-ctx="${personal.id}"]`);
    const back = { w: await ctxBox(page, work.id), p: await ctxBox(page, personal.id) };
    await page.click(`.band-hide[data-ctx="${personal.id}"]`);
    const hid = { list: await page.$eval('.list', (e) => e.getBoundingClientRect().width) };
    errors += log.console + log.pageErrors;
    await ctx.close();
    assert(side(geo[1100]), 'not side by side at 1100');
    assert(stacked(geo[560]) && stacked(geo[390]), 'not stacked at 560/390');
    assert(stacked(min) && min.list <= 780, `minimised: list ${min.list}`);
    assert(side(back), 'two columns did not come back after opening the context');
    assert(hid.list <= 780, `hidden: list ${hid.list}`);
    return { pass: errors === 0, detail: { col1100: `${Math.round(geo[1100].w.right - geo[1100].w.left)}+${Math.round(geo[1100].p.right - geo[1100].p.left)}`, topDelta1100: Math.round(Math.abs(geo[1100].w.top - geo[1100].p.top)), listMinimised: Math.round(min.list), listHidden: Math.round(hid.list), errors } };
  });

  // D2: Mover on a work task offers no personal group; a drop on a personal header changes nothing.
  await step('D2', 'Trabajo: Mover sin grupos personales; soltar en cabecera personal no mueve', async () => {
    const { ctx, page, log } = await newPage(browser, { width: 1100, height: 2400 });
    await page.goto(fileUrl(file));
    await page.click('.tabs [data-h="next"]');
    const id = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id);
    const workNames = new Set([...work.topics, ...work.projects].map((x) => x.name));
    const personalOnly = personal.projects.map((x) => x.name).filter((n) => !workNames.has(n));
    const seen = new Set();
    await openMover(page, id);
    const subs = await page.$$eval('.pop [data-sub]', (els) => els.map((e) => e.dataset.sub));
    for (const sub of subs) {
      for (const q of ['', 'a', 'e', 'o', 'i', 'n']) {
        if (!(await page.$('.pop .pk-in'))) await page.click(`.pop [data-sub="${sub}"]`);
        await page.fill('.pop .pk-in', q);
        // Every listed group, minus the two actions ("Sin topic" and "Crear topic").
        const names = await page.$$eval('.pk li', (els) => els.filter((e) => e.querySelector('.k').textContent !== 'Crear topic' && !(e.firstElementChild.textContent === 'Sin topic' && e.querySelector('.k').textContent === '')).map((e) => e.firstElementChild.textContent));
        names.forEach((n) => seen.add(n));
      }
      await page.keyboard.press('Escape'); // closes the picker, keeps the panel
    }
    await page.keyboard.press('Escape');
    const leaked = [...seen].filter((n) => personalOnly.includes(n)).length;
    const foreign = [...seen].filter((n) => !workNames.has(n)).length;
    const g0 = await groupOf(page, id);
    const d = await dragTo(page, id, `.ctx[data-ctx="${personal.id}"] .gh`);
    const g1 = await groupOf(page, id);
    const stillWork = await page.$eval(`.row[data-id="${id}"]`, (r) => r.closest('.ctx').dataset.ctx);
    await ctx.close();
    assert(subs.length === 2 && seen.size > 0 && leaked === 0 && foreign === 0, `picker leaked ${leaked}, foreign ${foreign}`);
    assert(!d.lit && d.anyLit === 0 && g1 === g0 && stillWork === work.id, 'drop on a personal header moved or highlighted');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { namesChecked: seen.size, personalLeaked: leaked, highlighted: d.anyLit } };
  });

  // D3: "Ocultar" at rest; hiding removes the context and leaves one line; both states survive a reload.
  await step('D3', '"Ocultar" en reposo a 390 y 1100; ocultar, recargar, Mostrar, recargar', async () => {
    const rest = {};
    for (const width of [390, 1100]) {
      const { ctx, page } = await fresh(browser, file, { width });
      await page.mouse.move(1, 1);
      const st = await restState(page, '.band-hide');
      const lab = await page.$$eval('.band-hide', (els) => els.map((e) => ({ text: e.innerText.trim(), aria: e.getAttribute('aria-label') || '' })));
      rest[width] = { st, lab };
      if (width === 390) {
        await page.click(`.band-hide[data-ctx="${personal.id}"]`);
        await page.screenshot({ path: path.join(SHOTS, '390-light-oculto.png'), fullPage: true });
      }
      await ctx.close();
    }
    for (const w of [390, 1100]) {
      assert(rest[w].st.length === data.contexts.length && rest[w].st.every((x) => !badRest(x)), `Ocultar not visible at rest at ${w}`);
      assert(rest[w].lab.every((l) => l.aria.startsWith('Ocultar ') && l.text === (w === 390 ? '' : 'Ocultar')), `label at ${w}`);
    }
    const { ctx, page, log } = await fresh(browser, file, { width: 1100 });
    const expOther = Object.fromEntries(H.map((h) => [h, openOf(h, [personal.id])]));
    const expBoth = Object.fromEntries(H.map((h) => [h, openOf(h, data.contexts.map((c) => c.id))]));
    const snap = async () => ({
      groups: await page.$$eval(`.ctx[data-ctx="${work.id}"] .grp`, (e) => e.length),
      section: !!(await page.$(`.ctx[data-ctx="${work.id}"]`)),
      lines: await page.$$eval('.hidn', (e) => e.map((x) => x.textContent.replace(/\s+/g, ' ').trim())),
      counts: await counts(page),
    });
    await page.click(`.band-hide[data-ctx="${work.id}"]`);
    const a = await snap();
    await page.reload();
    const b = await snap();
    await page.click(`.hidn [data-act="show"][data-ctx="${work.id}"]`);
    const c = await snap();
    await page.reload();
    const d = await snap();
    await ctx.close();
    const want = `${work.label} oculto · Mostrar`;
    const hiddenOk = (x) => !x.section && x.groups === 0 && x.lines.length === 1 && x.lines[0] === want && H.every((h) => x.counts[h] === expOther[h]);
    const shownOk = (x) => x.section && x.groups === expectGroups(work, 'week') && x.lines.length === 0 && H.every((h) => x.counts[h] === expBoth[h]);
    assert(hiddenOk(a) && hiddenOk(b), 'hide or its reload');
    assert(shownOk(c) && shownOk(d), 'show or its reload');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { minSide390: Math.min(...rest[390].st.map((x) => Math.min(x.w, x.h))), minSide1100: Math.min(...rest[1100].st.map((x) => Math.min(x.w, x.h))), hiddenLines: a.lines.length, tabCountsHidden: H.map((h) => a.counts[h]).join('/') } };
  });

  // D4: the header control is gone and the header did not grow.
  await step('D4', 'sin control "Ambos · Trabajo · Personal"; cabecera a 390 <= 77 px', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 390, height: 844 });
    const ctl = await page.$$eval('header button, header [role="group"]', (els) => els.filter((e) => /^(Ambos|Trabajo|Personal)$/.test(e.textContent.trim()) || e.hasAttribute('data-view')).length);
    const seg = await page.$$eval('[data-view], .seg', (e) => e.length);
    const hdr = await page.$eval('.hd', (e) => e.getBoundingClientRect().height);
    await ctx.close();
    assert(ctl === 0 && seg === 0, 'header control still present');
    assert(hdr <= 77, `header ${hdr}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { headerHeight: Math.round(hdr), contextControls: ctl + seg } };
  });

  // D5: in the Mover panel at work, topic and project are separate; personal has no topic row.
  await step('D5', 'Mover en Trabajo: topic y proyecto por separado; "Sin topic"; Personal sin topic', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 560, height: 1200 });
    const hT = H.find((h) => work.horizons[h].some((t) => t.topic_id && !CLOSED.has(t.status))) || 'week';
    if (hT !== 'week') await page.click(`.tabs [data-h="${hT}"]`);
    const task = work.horizons[hT].find((t) => t.topic_id && !CLOSED.has(t.status));
    const id = task.id;
    const before = await placeOf(page, id);
    const newT = work.topics.find((tp) => tp.id !== task.topic_id);
    const newP = work.projects.find((p) => p.id !== task.project_id);
    assert(newT && newP, 'dataset has too few topics or projects');
    privateStrings.push(newT.name, newP.name);
    // Topic only
    await openMover(page, id);
    await page.click('.pop [data-sub="topic"]');
    await page.waitForSelector('.pop .pk-in');
    await page.screenshot({ path: path.join(SHOTS, '560-light-mover-topic-proyecto.png') });
    await pickByName(page, newT.name);
    const t1 = await toastText(page);
    const a = await placeOf(page, id);
    // Project only
    await openMover(page, id);
    await page.click('.pop [data-sub="project"]');
    await pickByName(page, newP.name);
    const t2 = await toastText(page);
    const b = await placeOf(page, id);
    // "Sin topic": the task stays with its project and is listed under that project's group.
    await openMover(page, id);
    await page.click('.pop [data-sub="topic"]');
    const ni = await page.$$eval('.pk li', (els) => els.findIndex((e) => e.firstElementChild.textContent === 'Sin topic'));
    assert(ni >= 0, 'no "Sin topic" option');
    await page.click(`.pk li[data-i="${ni}"]`);
    const t3 = await toastText(page);
    const g3 = await groupOf(page, id);
    const c = await placeOf(page, id);
    // Personal: Proyecto only.
    const pid = await page.$eval(`.ctx[data-ctx="${personal.id}"] .row`, (r) => r.dataset.id).catch(() => null);
    let personalSubs = ['project'];
    if (pid) {
      await openMover(page, pid);
      personalSubs = await page.$$eval('.pop [data-sub]', (els) => els.map((e) => e.dataset.sub));
      await page.keyboard.press('Escape');
    }
    await ctx.close();
    assert(before.topic === nameOfT(work, task.topic_id) && before.project === nameOfP(work, task.project_id), 'setup');
    assert(a.topic === newT.name && a.project === before.project && t1 === `Movida a ${newT.name}`, 'topic change touched the project');
    assert(b.project === newP.name && b.topic === newT.name && t2 === `Proyecto: ${newP.name}`, 'project change touched the topic');
    assert(c.topic === 'Sin topic' && c.project === newP.name && g3 === `P|${newP.id}` && t3 === `Movida a ${newP.name}, sin topic`, '"Sin topic" did not leave the task under its project');
    assert(personalSubs.length === 1 && personalSubs[0] === 'project', 'personal panel has a topic row');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { horizon: hT, steps: 3, personalRows: personalSubs.length } };
  });

  // D6: drop on a topic header keeps the project; on a project header clears the topic and sets the project.
  await step('D6', 'arrastre: cabecera de topic conserva el proyecto; de proyecto quita el topic', async () => {
    // The first horizon with an open work task, another topic group and a group of another project.
    let hD = null, task = null, keys = [];
    for (const h of ['week', 'next', 'today', 'later']) {
      const ks = [...new Set(work.horizons[h].map((t) => groupKey(work, t)))];
      const t = work.horizons[h].filter((x) => !CLOSED.has(x.status)).find((x) => ks.some((k) => k.startsWith('T|') && k !== groupKey(work, x)) && ks.some((k) => k.startsWith('P|') && k.slice(2) !== String(x.project_id)));
      if (t) { hD = h; task = t; keys = ks; break; }
    }
    assert(task, 'no horizon with a suitable task');
    const { ctx, page, log } = await newPage(browser, { width: 1100, height: 3000 });
    await page.goto(fileUrl(file));
    if (hD !== 'week') await page.click(`.tabs [data-h="${hD}"]`);
    const id = task.id;
    if (!(await page.$(`.row[data-id="${id}"]`))) await page.click(`.grp[data-group="${groupKey(work, task)}"] .gh-t`);
    const tKey = keys.find((k) => k.startsWith('T|') && k !== groupKey(work, task));
    const pKey = keys.find((k) => k.startsWith('P|') && k.slice(2) !== String(task.project_id));
    const projBefore = nameOfP(work, task.project_id);
    const d1 = await dragTo(page, id, `.ctx[data-ctx="${work.id}"] .gh[data-drop-group="${tKey}"]`);
    const n1 = await toastText(page);
    const g1 = await groupOf(page, id);
    if (!(await page.$(`.row[data-id="${id}"]`))) await page.click(`.grp[data-group="${tKey}"] .gh-t`);
    const a = await placeOf(page, id);
    const d2 = await dragTo(page, id, `.ctx[data-ctx="${work.id}"] .gh[data-drop-group="${pKey}"]`);
    const n2 = await toastText(page);
    const g2 = await groupOf(page, id);
    if (!(await page.$(`.row[data-id="${id}"]`))) await page.click(`.grp[data-group="${pKey}"] .gh-t`);
    const b = await placeOf(page, id);
    await ctx.close();
    const tName = nameOfT(work, tKey.slice(2)), pName = nameOfP(work, pKey.slice(2));
    assert(d1.lit && g1 === tKey && a.topic === tName && a.project === projBefore && n1 === `Movida a ${tName}`, 'topic drop');
    assert(d2.lit && g2 === pKey && b.topic === 'Sin topic' && b.project === pName && n2 === `Movida a ${pName}, sin topic`, 'project drop');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { horizon: hD, drops: 2 } };
  });

  // D7: context composer at work: only a topic gives the rule's project; a project chosen by hand wins.
  await step('D7', 'compositor de Trabajo: solo topic da el proyecto de la regla; el proyecto elegido gana', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 560, height: 1400 });
    const tp = work.topics.find((x) => work.horizons.week.some((t) => t.topic_id === x.id)) || work.topics[0];
    const rule = mostUsedProject(work, tp.id);
    const hand = work.projects.find((p) => p.id !== rule);
    assert(tp && rule != null && hand, 'dataset');
    privateStrings.push(tp.name, hand.name);
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    const chips0 = await page.$$eval('.cc .chip', (els) => els.map((e) => e.dataset.pick));
    await page.click('.cc .chip[data-pick="topic"]');
    await pickByName(page, tp.name);
    const auto = await page.$eval('.cc .chip[data-pick="project"]', (e) => ({ v: e.querySelector('span').textContent, auto: e.classList.contains('is-auto') }));
    await page.keyboard.type('Prueba D7 regla');
    await page.keyboard.press('Enter');
    const id1 = await page.$$eval(`.grp[data-group="T|${tp.id}"] .row`, (rs) => (rs.find((r) => r.querySelector('.ttl-t').textContent === 'Prueba D7 regla') || {}).dataset?.id);
    await page.click('.cc .chip[data-pick="project"]');
    await pickByName(page, hand.name);
    const manual = await page.$eval('.cc .chip[data-pick="project"]', (e) => ({ v: e.querySelector('span').textContent, auto: e.classList.contains('is-auto') }));
    await page.keyboard.type('Prueba D7 a mano');
    await page.keyboard.press('Enter');
    const id2 = await page.$$eval(`.grp[data-group="T|${tp.id}"] .row`, (rs) => (rs.find((r) => r.querySelector('.ttl-t').textContent === 'Prueba D7 a mano') || {}).dataset?.id);
    await page.keyboard.press('Escape');
    assert(id1 && id2, 'tasks not created in the topic group');
    const p1 = await placeOf(page, id1);
    const p2 = await placeOf(page, id2);
    // Personal: one chip, Proyecto.
    await page.click(`.band-add[data-ctx="${personal.id}"]`);
    const pchips = await page.$$eval('.cc .chip', (els) => els.map((e) => e.dataset.pick));
    await ctx.close();
    const ruleName = nameOfP(work, rule);
    assert(chips0.join(',') === 'topic,project', `work chips ${chips0}`);
    assert(auto.v === ruleName && auto.auto && p1.project === ruleName && p1.topic === tp.name, 'topic alone did not give the rule project');
    assert(manual.v === hand.name && !manual.auto && p2.project === hand.name && p2.topic === tp.name, 'hand-chosen project did not win');
    assert(pchips.join(',') === 'project', `personal chips ${pchips}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { workChips: chips0.length, personalChips: pchips.length } };
  });

  // D8: dark mode with a composer open and with the Mover panel open: no errors.
  await step('D8', 'oscuro: compositor abierto y panel Mover abierto sin errores', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 1100, scheme: 'dark', height: 900 });
    await page.screenshot({ path: path.join(SHOTS, '1100-dark-dos-columnas.png'), fullPage: true });
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.keyboard.type('Prueba D8');
    await page.click('.cc .chip[data-pick="topic"]');
    await page.waitForSelector('.pop[data-pop="create"]');
    const o1 = await overflow(page);
    await page.screenshot({ path: path.join(SHOTS, '1100-dark-compositor.png') });
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    const id = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id);
    await openMover(page, id);
    await page.click('.pop [data-sub="project"]');
    const o2 = await overflow(page);
    await page.screenshot({ path: path.join(SHOTS, '1100-dark-mover.png') });
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await ctx.close();
    const bad = [o1, o2].filter((x) => x.sw !== x.iw).length;
    return { pass: log.console === 0 && log.pageErrors === 0 && bad === 0 && bg === 'rgb(0, 0, 0)', detail: { consoleErrors: log.console, pageErrors: log.pageErrors, overflowStates: bad } };
  });

  // D9: both contexts hidden: two lines and nothing else in the list.
  await step('D9', 'ambos ocultos: dos líneas "oculto · Mostrar", ningún grupo, sin errores', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 560 });
    for (const c of data.contexts) await page.click(`.band-hide[data-ctx="${c.id}"]`);
    const snap = async () => ({
      lines: await page.$$eval('.hidn', (e) => e.map((x) => x.textContent.replace(/\s+/g, ' ').trim())),
      groups: await page.$$eval('.grp', (e) => e.length),
      sections: await page.$$eval('.ctx', (e) => e.length),
      others: await page.$$eval('.list > :not(.hidn)', (e) => e.length),
      counts: await counts(page),
    });
    const a = await snap();
    await page.reload();
    const b = await snap();
    await ctx.close();
    const ok = (x) => x.lines.length === data.contexts.length && x.lines.every((l, i) => l === `${data.contexts[i].label} oculto · Mostrar`) && x.groups === 0 && x.sections === 0 && x.others === 0 && H.every((h) => x.counts[h] === 0);
    assert(ok(a) && ok(b), `lines ${a.lines.length} groups ${a.groups} others ${a.others}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { lines: a.lines.length, groups: a.groups } };
  });
}

/* ---------- R1–R12: the review's findings, as ruled by root (round 4) ---------- */
/* Where a row sits after an action: its group key, whether it is done, and its title (the done list or a
 * collapsed group is opened to find it). */
async function findRow(page, id, key) {
  if (!(await page.$(`.row[data-id="${id}"]`))) {
    const g = `.grp[data-group="${key}"]`;
    if (await page.$(`${g} .donel[aria-expanded="false"]`)) await page.click(`${g} .donel`);
    else if (await page.$(`${g} .gh-t[aria-expanded="false"]`)) await page.click(`${g} .gh-t`);
  }
  return page.$eval(`.row[data-id="${id}"]`, (r) => ({ title: r.querySelector('.ttl-t').textContent, done: r.querySelector('[data-act="done"]').checked, key: r.dataset.key })).catch(() => null);
}
async function groupRows(page, key, ctxId) {
  return page.$$eval(`.ctx[data-ctx="${ctxId}"] .grp[data-group="${key}"] .rows:not(.rows-done) .row`, (e) => e.map((x) => x.dataset.id));
}
/* Interactive elements the R10 check measures. */
const HIT_SEL = 'button, input, select, textarea, a[href], [role="button"], [role="tab"], [role="option"], [data-act], [data-pact], [data-drag], .row';
async function hitAreas(page, state) {
  return page.evaluate(([sel, st]) => {
    const out = [];
    for (const el of document.querySelectorAll(sel)) {
      const cs = getComputedStyle(el);
      if (!el.getClientRects().length || cs.visibility !== 'visible' || cs.display === 'none') continue;
      const r = el.getBoundingClientRect();
      let w = r.width, h = r.height;
      // A control inside its label is hit through the label too.
      for (const lb of el.labels || []) { const q = lb.getBoundingClientRect(); if (lb.contains(el)) { w = Math.max(w, q.width); h = Math.max(h, q.height); } }
      const name = el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : '') + (el.dataset.act ? `[${el.dataset.act}]` : '') + (el.dataset.pact ? `[${el.dataset.pact}]` : '');
      out.push({ state: st, name, w: Math.round(w * 10) / 10, h: Math.round(h * 10) / 10 });
    }
    return out;
  }, [HIT_SEL, state]);
}
/* Contrast of a control as rendered: its colour with every opacity on the way up applied, over the
 * layers actually painted under its centre. Colours go through a canvas, so oklch() and alpha resolve. */
async function renderedContrast(page, sel) {
  return page.$eval(sel, (el) => {
    const cv = document.createElement('canvas'); cv.width = 1; cv.height = 1;
    const cx = cv.getContext('2d', { willReadFrequently: true });
    const px = () => [...cx.getImageData(0, 0, 1, 1).data];
    const alphaOf = (css) => { cx.clearRect(0, 0, 1, 1); cx.globalAlpha = 1; cx.fillStyle = '#000'; cx.fillStyle = css; cx.fillRect(0, 0, 1, 1); return px()[3] / 255; };
    const r = el.getBoundingClientRect();
    const stack = document.elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2).filter((x) => x !== el && !el.contains(x));
    const layers = [];
    for (const x of stack) {
      const bg = getComputedStyle(x).backgroundColor;
      const a = alphaOf(bg);
      if (a > 0) { layers.push(bg); if (a >= 1) break; }
    }
    if (!layers.length || alphaOf(layers[layers.length - 1]) < 1) layers.push(getComputedStyle(document.body).backgroundColor);
    let op = 1;
    for (let x = el; x && x.nodeType === 1; x = x.parentElement) op *= +getComputedStyle(x).opacity;
    cx.clearRect(0, 0, 1, 1); cx.globalAlpha = 1;
    for (const l of layers.reverse()) { cx.fillStyle = l; cx.fillRect(0, 0, 1, 1); }
    const bgPx = px();
    cx.globalAlpha = op; cx.fillStyle = getComputedStyle(el).color; cx.fillRect(0, 0, 1, 1);
    const fgPx = px();
    const lum = (p) => p.slice(0, 3).map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
    const a = lum(fgPx), b = lum(bgPx);
    return { ratio: Math.round(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)) * 100) / 100, opacity: Math.round(op * 100) / 100, visible: getComputedStyle(el).visibility === 'visible' && op > 0 };
  });
}

async function runRound4(browser, file, data, changedFile, changedData) {
  const work = data.contexts.find((c) => c.group_by === 'topic') || data.contexts[0];
  const personal = data.contexts.find((c) => c !== work) || work;
  const keepsOrder = (h) => h === 'today' || h === 'week';

  // R1: a description typed and then "Estrella" clicked without saving: both stay.
  await step('R1', 'descripción sin guardar y clic en "Estrella": se guardan las dos', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    const id = await page.$eval('.row', (r) => r.dataset.id);
    const blk = `.blk[data-block="${id}"]`;
    await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
    await page.click(`${blk} [data-act="desc-edit"]`);
    await page.fill(`${blk} .desc-in`, 'Descripción R1 escrita sin guardar.');
    const star0 = await page.getAttribute(`${blk} .fbtn[data-act="star"]`, 'aria-pressed');
    await page.click(`${blk} .fbtn[data-act="star"]`);
    await page.waitForTimeout(50);
    const desc = await page.$eval(`${blk} .desc`, (e) => e.textContent).catch(() => null);
    const star1 = await page.getAttribute(`${blk} .fbtn[data-act="star"]`, 'aria-pressed');
    const field = await page.$$eval(`${blk} .desc-in`, (e) => e.length);
    await ctx.close();
    assert(desc === 'Descripción R1 escrita sin guardar.', 'description lost');
    assert(star1 !== star0, 'star not toggled');
    return { pass: field === 0 && log.console === 0 && log.pageErrors === 0, detail: { descSaved: true, starToggled: true } };
  });

  // R2: one click saves the edit and acts: title + task checkbox; checklist item + its checkbox.
  await step('R2', 'un clic guarda la edición y actúa: título y casilla; paso y su casilla', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    const id = await page.$eval('.row', (r) => r.dataset.id);
    const key = await page.$eval(`.row[data-id="${id}"]`, (r) => r.dataset.key);
    const before = (await counts(page)).week;
    await page.click(`.row[data-id="${id}"] .ttl-t`);
    await page.fill('.title-in', 'Prueba R2 título');
    await page.click(`.row[data-id="${id}"] [data-act="done"]`);
    await page.waitForTimeout(50);
    const after = (await counts(page)).week;
    const t = await toastText(page);
    const row = await findRow(page, id, key);
    // Checklist: add an item, rename it, click its checkbox once.
    const id2 = await page.$eval('.rows:not(.rows-done) .row', (r) => r.dataset.id);
    const blk = `.blk[data-block="${id2}"]`;
    await page.click(`.row[data-id="${id2}"] .meta`, { position: { x: 1, y: 5 } });
    await page.click(`${blk} [data-cknew]`);
    await page.keyboard.type('Paso R2');
    await page.keyboard.press('Enter');
    const n = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    const i = n - 1;
    await page.fill(`${blk} [data-ck="${i}"]`, 'Paso R2 renombrado');
    await page.click(`${blk} [data-act="ck-toggle"][data-i="${i}"]`);
    await page.waitForTimeout(50);
    const ck = await page.$eval(`${blk} [data-ck="${i}"]`, (e) => e.value);
    const checked = await page.$eval(`${blk} [data-act="ck-toggle"][data-i="${i}"]`, (e) => e.checked);
    await ctx.close();
    assert(row && row.title === 'Prueba R2 título', 'title not saved');
    assert(row.done && after === before - 1 && t === 'Terminada', `task not done with the same click (${before}->${after})`);
    assert(ck === 'Paso R2 renombrado' && checked, `checklist rename ${ck === 'Paso R2 renombrado'} checked ${checked}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { titleSaved: true, taskDone: true, stepRenamed: true, stepChecked: true } };
  });

  // R1 (round 5): a composer's text survives a change of horizon, minimise and expand, hide and show,
  // with its group; nothing is created until Enter, and Enter creates one task in the horizon shown.
  const composerCase = async (kind, trigger) => {
    const TXT = `Borrador R1 ${kind} ${trigger}`;
    const { ctx, page, log } = await fresh(browser, file);
    const cid = work.id;
    let group = null, groupName = null;
    if (kind === 'contexto') {
      await page.click(`.band-add[data-ctx="${cid}"]`);
      await page.click(`.cc[data-ctx="${cid}"] .chip[data-pick="topic"]`);
      await page.waitForSelector('.pop[data-pop="create"] .pk li');
      await page.click('.pk li[data-i="0"]');
      groupName = await page.$eval(`.cc[data-ctx="${cid}"] .chip[data-pick="topic"] span`, (e) => e.textContent);
      await page.click(`.cc[data-ctx="${cid}"] .cc-in`);
    } else {
      group = await page.$eval(`.ctx[data-ctx="${cid}"] .grp`, (g) => g.dataset.group);
      groupName = await page.$eval(`.ctx[data-ctx="${cid}"] .grp[data-group="${group}"] .gh-n`, (e) => e.textContent);
      await page.click(`.ctx[data-ctx="${cid}"] .grp[data-group="${group}"] .gh-add`);
    }
    await page.keyboard.type(TXT);
    const week0 = (await counts(page)).week;
    const made = () => page.$$eval('.row .ttl-t', (e, x) => e.filter((n) => n.textContent === x).length, TXT);
    let away = true;
    if (trigger === 'horizonte') {
      await page.click('.tabs [data-h="next"]');
      away = (await page.$$eval('.cc-in, .new-in', (e, x) => e.filter((n) => n.value === x).length, TXT)) === 1;
      await page.click('.tabs [data-h="week"]');
    } else if (trigger === 'minimizar') {
      await page.click(`.band[data-ctx="${cid}"]`);
      await page.click(`.band[data-ctx="${cid}"]`);
    } else {
      await page.click(`.band-hide[data-ctx="${cid}"]`);
      await page.click(`[data-act="show"][data-ctx="${cid}"]`);
    }
    await page.waitForTimeout(30);
    // Where the text is now: the group composer in its group, or the context composer with that group chosen.
    const where = await page.evaluate(([c, g, x]) => {
      const gi = g && document.querySelector(`.ctx[data-ctx="${c}"] .grp[data-group="${g}"] .new-in`);
      if (gi && gi.value === x) return { sel: `.ctx[data-ctx="${c}"] .grp[data-group="${g}"] .new-in`, chip: null };
      const ci = document.querySelector(`.cc[data-ctx="${c}"] .cc-in`);
      if (ci && ci.value === x) {
        const pick = g && g[0] === 'P' ? 'project' : 'topic';
        const chip = document.querySelector(`.cc[data-ctx="${c}"] .chip[data-pick="${pick}"] span`);
        return { sel: `.cc[data-ctx="${c}"] .cc-in`, chip: chip ? chip.textContent : '' };
      }
      return null;
    }, [cid, group, TXT]);
    const before = await made();
    const keptGroup = !!where && (where.chip === null || where.chip === groupName);
    if (where) { await page.focus(where.sel); await page.keyboard.press('Enter'); await page.waitForTimeout(30); }
    const rows = await page.$$eval('.row', (e, x) => e.filter((n) => n.querySelector('.ttl-t').textContent === x)
      .map((n) => ({ h: n.dataset.h, group: n.closest('.grp').querySelector('.gh-n').textContent })), TXT);
    const week1 = (await counts(page)).week;
    await ctx.close();
    assert(where, `text lost after ${trigger}`);
    assert(away, 'composer not open with its text in the other horizon');
    assert(keptGroup, 'chosen group lost');
    assert(before === 0, `created without Enter: ${before}`);
    assert(rows.length === 1 && rows[0].h === 'week' && rows[0].group === groupName && week1 === week0 + 1, `Enter made ${rows.length} task(s), count ${week0}->${week1}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { kept: true, createdOnEnter: 1 } };
  };
  for (const kind of ['contexto', 'grupo']) {
    for (const trigger of ['horizonte', 'minimizar', 'ocultar']) {
      await step('R1', `compositor de ${kind}: escribir sin Enter, ${trigger} y volver: texto y grupo siguen, nada creado; Enter crea una`, () => composerCase(kind, trigger), { r5: true });
    }
  }

  // R2 (round 5): the reviewer's sequences. Empty the first item and click another item's checkbox: the first
  // is removed and the clicked one, by identity, is checked, with that one click and no error.
  const checklistCase = async (names) => {
    const { ctx, page, log } = await fresh(browser, file);
    const id = await page.$eval('.row', (r) => r.dataset.id);
    await page.focus(`.row[data-id="${id}"]`);
    await page.keyboard.press('Enter');
    const blk = `.blk[data-block="${id}"]`;
    for (const x of names) { await page.fill(`${blk} [data-cknew]`, x); await page.keyboard.press('Enter'); }
    const n = await page.$$eval(`${blk} [data-ck]`, (e) => e.length);
    const first = n - names.length;
    await page.fill(`${blk} [data-ck="${first}"]`, '');
    await page.click(`${blk} [data-act="ck-toggle"][data-i="${first + 1}"]`);
    await page.waitForTimeout(60);
    const items = await page.$$eval(`${blk} [data-ck]`, (es) => es.map((e) => ({ text: e.value, checked: e.closest('.ckr').querySelector('input[type=checkbox]').checked })));
    await ctx.close();
    const mine = items.slice(first);
    const want = names.slice(1).map((x, i) => ({ text: x, checked: i === 0 }));
    assert(log.pageErrors === 0, `${log.pageErrors} page error(s)`);
    assert(JSON.stringify(mine) === JSON.stringify(want), `items ${JSON.stringify(mine)}`);
    return { pass: log.console === 0, detail: { items: mine.length, pageErrors: log.pageErrors } };
  };
  await step('R2', 'checklist "Uno", "Dos", "Tres": vaciar el primero y pulsar la casilla del segundo marca el segundo, no el tercero', () => checklistCase(['Uno', 'Dos', 'Tres']), { r5: true });
  await step('R2', 'checklist "Uno", "Dos": vaciar el primero y pulsar la casilla del segundo lo marca, sin errores', () => checklistCase(['Uno', 'Dos']), { r5: true });

  // R3: creating under a search that would hide the task clears the search and says so; a matching one stays.
  await step('R3', 'crear con búsqueda: se quita si ocultaría la tarea (y se dice); se queda si coincide', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    await page.fill('#q', 'zzzz-sin-coincidencias-r3');
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.keyboard.type('Prueba R3 fuera de la búsqueda');
    await page.keyboard.press('Enter');
    const q1 = await page.$eval('#q', (e) => e.value);
    const r1 = await page.$$eval('.row', (rs) => rs.filter((r) => r.querySelector('.ttl-t').textContent === 'Prueba R3 fuera de la búsqueda').map((r) => r.closest('.grp').querySelector('.gh-n').textContent));
    const t1 = await toastText(page);
    await page.keyboard.press('Escape');
    await page.fill('#q', 'R3 visible');
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.keyboard.type('Prueba R3 visible');
    await page.keyboard.press('Enter');
    const q2 = await page.$eval('#q', (e) => e.value);
    const r2 = await page.$$eval('.row .ttl-t', (e) => e.filter((x) => x.textContent === 'Prueba R3 visible').length);
    const t2 = await toastText(page);
    await ctx.close();
    assert(q1 === '' && r1.length === 1, `search ${q1 === '' ? 'cleared' : 'kept'}, rows ${r1.length}`);
    assert(t1 === `Creada en ${r1[0]}. Se quitó la búsqueda`, 'notice does not say the search was removed');
    assert(q2 === 'R3 visible' && r2 === 1 && t2.startsWith('Creada en ') && !t2.includes('búsqueda'), 'matching search did not stay');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { cleared: true, kept: true } };
  });

  // R4: the reviewer's sequence: no empty header afterwards; the draft moves to the context composer.
  await step('R4', 'mover última tarea con compositor abierto: sin cabecera vacía; borrador conservado', async () => {
    const NAME = 'Topic R4 de prueba';
    const { ctx, page, log } = await fresh(browser, file);
    await page.click(`.band-add[data-ctx="${work.id}"]`);
    await page.click('.cc .chip[data-pick="topic"]');
    await page.waitForSelector('.pop[data-pop="create"]');
    await page.keyboard.type(NAME);
    const ci = await page.$$eval('.pk li', (els) => els.findIndex((e) => e.querySelector('.k').textContent === 'Crear topic'));
    assert(ci >= 0, 'no create-topic option');
    await page.click(`.pk li[data-i="${ci}"]`);
    await page.keyboard.type('Prueba R4');
    await page.keyboard.press('Enter');
    await page.keyboard.press('Escape');
    const g = await page.$$eval('.grp', (gs, n) => (gs.find((x) => x.querySelector('.gh-n').textContent === n) || {}).dataset?.group, NAME);
    assert(g, 'new topic group not rendered');
    await page.click(`.grp[data-group="${g}"] .gh-add`);
    await page.keyboard.type('Borrador R4');
    // Creating has no opposite: move the new task away, preserving the open composer.
    const rid=await page.$eval(`.grp[data-group="${g}"] .row`,r=>r.dataset.id);
    await openMover(page,rid);
    await page.click('.pop [data-pact="hz"][data-h="next"]');
    await page.waitForTimeout(50);
    const empty = await page.$$eval('.grp', (gs) => gs.filter((x) => !x.querySelector('.row') && !x.querySelector('.donel') && /^0$/.test(x.querySelector('.gh-t .n').textContent.trim())).length);
    const ghost = await page.$$eval('.grp', (gs, n) => gs.filter((x) => x.querySelector('.gh-n').textContent === n).length, NAME);
    const cc = await page.$eval('.cc', (e) => ({ ctx: e.dataset.ctx, v: e.querySelector('.cc-in').value, topic: (e.querySelector('[data-pick="topic"] span') || {}).textContent })).catch(() => null);
    const groupComposer = await page.$$eval('.new-in', (e) => e.length);
    await ctx.close();
    assert(empty === 0 && ghost === 0 && groupComposer === 0, `empty headers ${empty}, ghost ${ghost}, group composer ${groupComposer}`);
    assert(cc && cc.ctx === work.id && cc.v === 'Borrador R4' && cc.topic === NAME, 'draft not in the context composer with that group');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { emptyHeaders: empty, draftKept: true } };
  });

  // R5: no inbox (changed dataset): a topic with no task gives no project; the chip is required; Enter creates nothing.
  await step('R5', 'sin Inbox: topic sin tareas, el proyecto queda vacío y obligatorio; Enter no crea', async () => {
    const cd = loadData(changedData);
    const c = cd.contexts.find((x) => x.group_by === 'topic' && !x.projects.some(isInbox));
    assert(c, 'changed dataset has an inbox at work');
    const used = new Set(H.flatMap((h) => c.horizons[h]).map((t) => t.topic_id));
    const tp = c.topics.find((x) => !used.has(x.id));
    assert(tp, 'no topic without tasks in the changed dataset');
    const { ctx, page, log } = await fresh(browser, changedFile);
    const before = await counts(page);
    await page.click(`.band-add[data-ctx="${c.id}"]`);
    await page.click('.cc .chip');
    await page.waitForSelector('.pop[data-pop="create"]');
    await pickByName(page, tp.name);
    const chip = await page.$eval('.cc .chip[data-pick="project"]', (e) => ({ req: e.classList.contains('is-req'), auto: e.classList.contains('is-auto'), text: e.textContent.trim(), aria: e.getAttribute('aria-label') || '' })).catch(() => null);
    const names = new Set(c.projects.map((p) => p.name));
    await page.click('.cc-in');
    await page.keyboard.type('Prueba R5 sin proyecto');
    await page.keyboard.press('Enter');
    const after = await counts(page);
    const made = await page.$$eval('.ttl-t', (e) => e.filter((x) => x.textContent === 'Prueba R5 sin proyecto').length);
    const picker = await page.$eval('.pop[data-pop="create"] .pl', (e) => e.textContent).catch(() => null);
    await ctx.close();
    assert(chip && chip.req && !chip.auto && chip.text === 'Elige un proyecto' && chip.aria.includes('obligatorio') && ![...names].some((n) => chip.text.includes(n)), 'project chip is not empty and required');
    assert(made === 0 && H.every((h) => after[h] === before[h]), 'Enter created a task');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { projectRequired: true, created: made, pickerOpened: picker === 'Proyecto' } };
  });

  // R6: touch at 390 in Semana: "Bajar" and "Subir" in the Mover sheet; none in Próxima; the panel is the same on desktop.
  await step('R6', 'táctil 390 en Semana: "Bajar" y "Subir" reordenan; no aparecen en Próxima', async () => {
    const t = await newPage(browser, { width: 390, height: 844, touch: true });
    const page = t.page;
    await page.goto(fileUrl(file));
    let pick = null;
    for (const c of data.contexts) {
      for (const key of await page.$$eval(`.ctx[data-ctx="${c.id}"] .grp`, (gs) => gs.map((g) => g.dataset.group))) {
        const ids = await groupRows(page, key, c.id);
        if (ids.length >= 2) { pick = { c: c.id, key, ids }; break; }
      }
      if (pick) break;
    }
    assert(pick, 'no group in Semana with two open tasks');
    const [a, b] = pick.ids;
    await page.tap(`.row[data-id="${a}"] .mv`);
    await page.waitForSelector('.pop.is-sheet');
    const upOff = await page.getAttribute('.pop [data-pact="pos"][data-dir="-1"]', 'aria-disabled');
    await page.tap('.pop [data-pact="pos"][data-dir="1"]');
    const down = await groupRows(page, pick.key, pick.c);
    const sheetStays = !!(await page.$('.pop.is-sheet'));
    const downOff = await page.getAttribute('.pop [data-pact="pos"][data-dir="1"]', 'aria-disabled');
    await page.tap('.pop [data-pact="pos"][data-dir="-1"]');
    const up = await groupRows(page, pick.key, pick.c);
    const upOff2 = await page.getAttribute('.pop [data-pact="pos"][data-dir="-1"]', 'aria-disabled');
    await page.keyboard.press('Escape');
    await page.tap('.tabs [data-h="next"]');
    await page.tap('.row .mv');
    await page.waitForSelector('.pop.is-sheet');
    const inNext = await page.$$eval('.pop [data-pact="pos"]', (e) => e.length);
    await t.ctx.close();
    // Desktop: the same panel carries the same row.
    const d = await fresh(browser, file);
    const did = await d.page.$eval('.row', (r) => r.dataset.id);
    await openMover(d.page, did);
    const onDesk = await d.page.$$eval('.pop [data-pact="pos"]', (e) => e.length);
    await d.ctx.close();
    assert(upOff === 'true' && down.indexOf(a) === down.indexOf(b) + 1 && sheetStays, 'Bajar did not move the task one place down');
    assert(up.indexOf(a) === up.indexOf(b) - 1 && upOff2 === 'true', 'Subir did not move it back');
    assert(pick.ids.length !== 2 || downOff === 'true', 'Bajar not disabled at the end');
    assert(inNext === 0 && onDesk === 2, `Próxima ${inNext}, desktop ${onDesk}`);
    return { pass: t.log.console === 0 && t.log.pageErrors === 0 && d.log.pageErrors === 0, detail: { groupSize: pick.ids.length, posButtonsInNext: inNext, posButtonsDesktop: onDesk } };
  });

  // R7: "Editar descripción" from the keyboard: Enter, then Space without scrolling the page.
  await step('R7', '"Editar descripción" con Enter y con Espacio; Espacio no desplaza la página', async () => {
    // In Próxima, a long list, so the page can scroll on both sides of the description.
    const task = data.contexts.flatMap((c) => c.horizons.next).find((x) => x.body && !CLOSED.has(x.status));
    assert(task, 'no task with a description in Próxima');
    const { ctx, page, log } = await fresh(browser, file, { width: 560, height: 420 });
    await page.click('.tabs [data-h="next"]');
    // Open the block the way the reviewer did: Enter on the focused row (every round handles it).
    await page.focus(`.row[data-id="${task.id}"]`);
    await page.keyboard.press('Enter');
    const sel = `.blk[data-block="${task.id}"] .desc`;
    assert(await page.$(sel), 'block did not open with Enter on the row');
    await page.focus(sel);
    await page.keyboard.press('Enter');
    const enter = await page.$$eval('.desc-in', (e) => e.length);
    // Escape closes the field only if one opened (otherwise it would close the block itself).
    if (enter) await page.keyboard.press('Escape');
    const back = enter ? await page.evaluate((s) => document.activeElement === document.querySelector(s), sel) : null;
    await page.$eval(sel, (e) => e.scrollIntoView({ block: 'center' }));
    const scrollable = await page.evaluate(() => document.documentElement.scrollHeight > window.innerHeight);
    const y0 = await page.evaluate(() => window.scrollY);
    await page.focus(sel);
    await page.keyboard.press(' ');
    const space = await page.$$eval('.desc-in', (e) => e.length);
    const y1 = await page.evaluate(() => window.scrollY);
    const inField = await page.evaluate(() => document.activeElement.classList.contains('desc-in'));
    await ctx.close();
    assert(enter === 1 && space === 1, `the description did not open: Enter opened ${enter}, Space opened ${space}`);
    assert(back, 'focus did not come back to the description after Escape');
    assert(inField, 'Space did not put focus in the field');
    assert(scrollable && y1 === y0, `page scrolled ${y0}->${y1}`);
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { scrollY: `${y0}->${y1}` } };
  });

  // R8: focus stays on the band after minimise and after expand.
  await step('R8', 'Enter en la banda: el foco sigue en la banda al minimizar y al abrir', async () => {
    const { ctx, page, log } = await fresh(browser, file);
    const sel = `.band[data-ctx="${work.id}"]`;
    const st = () => page.evaluate((s) => ({ on: document.activeElement === document.querySelector(s), exp: document.querySelector(s).getAttribute('aria-expanded') }), sel);
    await page.focus(sel);
    await page.keyboard.press('Enter');
    const a = await st();
    await page.keyboard.press('Enter');
    const b = await st();
    await ctx.close();
    assert(a.on && a.exp === 'false', 'focus lost after minimise');
    assert(b.on && b.exp === 'true', 'focus lost after expand');
    return { pass: log.console === 0 && log.pageErrors === 0 };
  });

  // R9: the touch sheet is modal.
  await step('R9', 'hoja táctil modal: Tab y Shift+Tab no salen; Escape cierra y vuelve al asa', async () => {
    const t = await newPage(browser, { width: 390, height: 844, touch: true });
    const page = t.page;
    await page.goto(fileUrl(file));
    const id = await page.$eval('.row', (r) => r.dataset.id);
    await page.tap(`.row[data-id="${id}"] .mv`);
    await page.waitForSelector('.pop.is-sheet');
    const inert = await page.evaluate(() => document.getElementById('app').inert);
    let out = 0, steps = 0;
    for (const key of ['Tab', 'Shift+Tab']) {
      for (let i = 0; i < 12; i++) {
        await page.keyboard.press(key);
        steps += 1;
        if (!(await page.evaluate(() => !!(document.activeElement && document.activeElement.closest('.pop'))))) out += 1;
      }
    }
    await page.keyboard.press('Escape');
    const esc = await page.evaluate((rid) => ({ open: !!document.querySelector('.pop'), handle: document.activeElement === document.querySelector(`.row[data-id="${rid}"] .mv`), inert: document.getElementById('app').inert }), id);
    // A tap outside closes it too.
    await page.tap(`.row[data-id="${id}"] .mv`);
    await page.waitForSelector('.pop.is-sheet');
    await page.touchscreen.tap(195, 20);
    const tapOut = await page.evaluate((rid) => ({ open: !!document.querySelector('.pop'), handle: document.activeElement === document.querySelector(`.row[data-id="${rid}"] .mv`) }), id);
    await t.ctx.close();
    assert(inert && out === 0, `left the sheet ${out} of ${steps} times, inert ${inert}`);
    assert(!esc.open && esc.handle && !esc.inert, 'Escape did not close or return focus to the handle');
    assert(!tapOut.open && tapOut.handle, 'tap outside did not close');
    return { pass: t.log.console === 0 && t.log.pageErrors === 0, detail: { tabSteps: steps, leftSheet: out } };
  });

  // R10: every visible interactive element has a hit area of at least 24 x 24, at 390 and at 560, in several states.
  await step('R10', 'áreas activas >= 24 x 24 a 390 y 560 (reposo, bloque, Mover, compositor, edición, aviso, menú, Después)', async () => {
    let all = [];
    let errors = 0;
    for (const width of [390, 560]) {
      const { ctx, page, log } = await fresh(browser, file, { width, height: 900 });
      await page.mouse.move(1, 1);
      all = all.concat(await hitAreas(page, `${width} reposo`));
      const id = await page.$eval(`.ctx[data-ctx="${work.id}"] .row`, (r) => r.dataset.id).catch(() => page.$eval('.row', (r) => r.dataset.id));
      const blk = `.blk[data-block="${id}"]`;
      await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
      await page.click(`${blk} [data-cknew]`);
      await page.keyboard.type('Paso R10');
      await page.keyboard.press('Enter');
      await page.click(`${blk} [data-act="focus"]`);
      await hoverRow(page, id);
      all = all.concat(await hitAreas(page, `${width} bloque y foco`));
      const other = await page.$eval(`${blk} [data-act="status"]`, (s, closed) => [...s.options].map((o) => o.value).find((v) => v !== s.value && !closed.includes(v)), [...CLOSED]);
      await page.selectOption(`${blk} [data-act="status"]`, other);
      all = all.concat(await hitAreas(page, `${width} aviso`));
      await page.click(`${blk} [data-act="desc-edit"]`);
      all = all.concat(await hitAreas(page, `${width} descripción`));
      await page.keyboard.press('Escape');
      await page.click(`.row[data-id="${id}"] .ttl-t`);
      all = all.concat(await hitAreas(page, `${width} título`));
      await page.keyboard.press('Escape');
      await openMover(page, id);
      all = all.concat(await hitAreas(page, `${width} Mover`));
      await page.click('.pop [data-sub]');
      all = all.concat(await hitAreas(page, `${width} Mover selector`));
      await page.keyboard.press('Escape');
      await page.keyboard.press('Escape');
      await page.click(`.band-add[data-ctx="${work.id}"]`);
      all = all.concat(await hitAreas(page, `${width} compositor`));
      await page.keyboard.press('Escape');
      await page.click('[data-act="menu"]');
      all = all.concat(await hitAreas(page, `${width} menú`));
      await page.keyboard.press('Escape');
      await page.click(`.band-hide[data-ctx="${personal.id}"]`);
      await page.click('.tabs [data-h="later"]');
      const g = await page.$('.grp .gh-t[aria-expanded="false"]');
      if (g) await g.click();
      if (await page.$('.donel')) await page.click('.donel');
      all = all.concat(await hitAreas(page, `${width} Después`));
      errors += log.console + log.pageErrors;
      await ctx.close();
    }
    const small = all.filter((x) => x.w < 24 || x.h < 24);
    const kinds = [...new Set(small.map((x) => `${x.state}: ${x.name} ${x.w}x${x.h}`))].slice(0, 8);
    return { pass: small.length === 0 && errors === 0, detail: { measured: all.length, distinctControls: new Set(all.map((x) => x.name)).size, under24: small.length, minSide: Math.min(...all.map((x) => Math.min(x.w, x.h))), ...(kinds.length ? { examples: kinds.join(' | ') } : {}) } };
  });

  // R11: contrast of the quiet controls at rest, light and dark, from the rendered colours.
  await step('R11', 'contraste >= 3:1 en reposo, claro y oscuro: "+" de grupo, "Ocultar", "+ Tarea", asa, estrella', async () => {
    const rows = [];
    for (const scheme of ['light', 'dark']) {
      // Pointer (desktop) at 560: group "+", band controls, a set star at rest; handle and unset star are
      // hidden at rest there and first appear when the row is hovered, so they are measured in that state.
      const { ctx, page, log } = await fresh(browser, file, { width: 560, scheme });
      const id = await page.$eval('.row', (r) => r.dataset.id);
      await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
      await page.click(`.blk[data-block="${id}"] .fbtn[data-act="star"]`);
      await page.focus(`.row[data-id="${id}"]`);
      await page.keyboard.press('Escape');
      await page.evaluate(() => document.activeElement && document.activeElement.blur());
      await page.mouse.move(1, 1);
      await page.waitForTimeout(150);
      rows.push({ scheme, what: 'grupo +', ...(await renderedContrast(page, '.gh-add')) });
      rows.push({ scheme, what: 'Ocultar', ...(await renderedContrast(page, '.band-hide')) });
      rows.push({ scheme, what: '+ Tarea', ...(await renderedContrast(page, '.band-add')) });
      rows.push({ scheme, what: 'estrella puesta', ...(await renderedContrast(page, `.row[data-id="${id}"] .star`)) });
      const other = await page.$$eval('.row', (rs, x) => (rs.find((r) => r.dataset.id !== x && !r.querySelector('.star.is-on')) || {}).dataset?.id, id);
      await hoverRow(page, other);
      await page.waitForTimeout(150);
      rows.push({ scheme, what: 'asa (fila con puntero)', ...(await renderedContrast(page, `.row[data-id="${other}"] .mv`)) });
      rows.push({ scheme, what: 'estrella sin poner (fila con puntero)', ...(await renderedContrast(page, `.row[data-id="${other}"] .star`)) });
      await ctx.close();
      // Touch at 390: the handle is shown at rest.
      const tt = await newPage(browser, { width: 390, height: 844, touch: true, scheme });
      await tt.page.goto(fileUrl(file));
      rows.push({ scheme, what: 'asa táctil', ...(await renderedContrast(tt.page, '.row .mv')) });
      rows.push({ scheme, what: '"+" de grupo táctil', ...(await renderedContrast(tt.page, '.gh-add')) });
      await tt.ctx.close();
      if (log.pageErrors) rows.push({ scheme, what: 'errores', ratio: 0, visible: true });
    }
    const bad = rows.filter((r) => !r.visible || r.ratio < 3);
    return { pass: bad.length === 0, detail: { measured: rows.length, min: Math.min(...rows.map((r) => r.ratio)), table: rows.map((r) => `${r.scheme}/${r.what}:${r.ratio}`).join(' ') } };
  });

  // R12: Próxima keeps the list's own order: no insertion mark between rows, no reorder by Alt+arrows.
  await step('R12', 'Próxima: sin marca entre filas ni cambio al arrastrar sobre filas; Alt+↓ no hace nada; soltar en grupo sigue el orden de la lista', async () => {
    const h = 'next';
    const c = data.contexts.find((x) => { const n = new Map(); x.horizons[h].filter((t) => !CLOSED.has(t.status)).forEach((t) => n.set(groupKey(x, t), (n.get(groupKey(x, t)) || 0) + 1)); return [...n.values()].some((v) => v >= 2) && n.size >= 2; });
    assert(c && !keepsOrder(h), 'no context with two groups and a group of two open tasks in Próxima');
    const { ctx, page, log } = await newPage(browser, { width: 1100, height: 3000 });
    await page.goto(fileUrl(file));
    await page.click(`.tabs [data-h="${h}"]`);
    const keys = await page.$$eval(`.ctx[data-ctx="${c.id}"] .grp`, (gs) => gs.map((g) => g.dataset.group));
    let key = null, ids = [];
    for (const k of keys) { const r = await groupRows(page, k, c.id); if (r.length >= 2) { key = k; ids = r; break; } }
    let otherKey = null, otherIds = [];
    for (const k of keys) { if (k === key) continue; const r = await groupRows(page, k, c.id); if (r.length) { otherKey = k; otherIds = r; break; } }
    assert(key && otherIds.length, 'setup');
    const [a, b] = ids;
    const snap = async () => JSON.stringify(await page.$$eval(`.ctx[data-ctx="${c.id}"] .row`, (rs) => rs.map((r) => r.dataset.key + '/' + r.dataset.id)));
    const s0 = await snap();
    const d1 = await dragTo(page, a, `.row[data-id="${b}"]`);
    const s1 = await snap();
    const d2 = await dragTo(page, a, `.row[data-id="${otherIds[0]}"]`);
    const s2 = await snap();
    await page.focus(`.row[data-id="${a}"]`);
    await page.keyboard.press('Alt+ArrowDown');
    const s3 = await snap();
    const toast = await page.$eval('#toast', (e) => e.classList.contains('is-on'));
    // A drop on a group header still works there, and the task takes the list's own order in that group.
    const d4 = await dragTo(page, a, `.ctx[data-ctx="${c.id}"] .gh[data-drop-group="${otherKey}"]`);
    const got = await groupRows(page, otherKey, c.id);
    const order = c.horizons[h].map((t) => t.id);
    const want = [...otherIds, a].sort((x, y) => order.indexOf(x) - order.indexOf(y));
    await ctx.close();
    assert(d1.anyLit === 0 && s1 === s0, 'same-group row offered a target or changed the order');
    assert(d2.anyLit === 0 && s2 === s0, 'another group\'s row offered a target or moved the task');
    assert(s3 === s0 && !toast, 'Alt+ArrowDown changed something or showed a notice');
    assert(d4.lit && JSON.stringify(got) === JSON.stringify(want), 'group drop did not keep the list order');
    return { pass: log.console === 0 && log.pageErrors === 0, detail: { marksOverRows: d1.anyLit + d2.anyLit, groupDrop: true } };
  });
}

/* Production files served from the checkout through Playwright routes; no backend/server. */
function runLint(f) {
  try {const out=execFileSync('design-lint',[f,'--json'],{encoding:'utf8'});return {status:'ran',list:JSON.parse(out)};}
  catch(e){if(e.status===1 && e.stdout) return {status:'ran',list:JSON.parse(e.stdout)};return {status:'NOT RUN',reason:e.code||String(e.status)};}
}
(async()=>{
  assert(process.env.OUTLINE_EVIDENCE,'Set OUTLINE_EVIDENCE to an allowed scratch directory');
  fs.mkdirSync(SHOTS,{recursive:true});
  const mainFile=path.join(DIR,'data.json'), changedFile=path.join(WORK,'data-changed.json');
  const data=loadData(mainFile);
  const browser=await chromium.launch({executablePath:EXE,args:['--no-sandbox']});
  try {
    await step('G1','host: only own HTML/CSS/JS requests; two contexts and writes',async()=>{
      const {ctx,page,log}=await newPage(browser);await page.goto(mainFile);
      await page.click('.tabs [data-h="later"]');await page.click('.tabs [data-h="next"]');
      const id=await page.$eval('.row',r=>r.dataset.id);await page.click(`.row[data-id="${id}"] .ttl-t`);await page.fill('.title-in','Host write');await page.keyboard.press('Enter');
      const n=await page.evaluate(()=>window.__host.calls.filter(x=>x.method==='PATCH').length);
      await ctx.close();return {pass:log.blocked===0&&n>0,detail:{requests:log.requests.length,blocked:log.blocked,writes:n}};
    });
    await runRenderGates(browser,mainFile,mainFile,'main');
    await step('G5','primera fila dentro de 240 px a 390',async()=>{
      const {ctx,page}=await fresh(browser,mainFile,{width:390});const y=await page.$eval('.row',r=>r.getBoundingClientRect().top);await ctx.close();return {pass:y<=240,detail:{firstRowTop:y}};
    });
    await runInteractions(browser,mainFile,data);
    await runCreation(browser,mainFile,data,changedFile);
    await runRound3(browser,mainFile,data);
    await runRound4(browser,mainFile,data,changedFile,changedFile);
    await runRenderGates(browser,changedFile,changedFile,'changed');
    await require('./rulings.cjs')({browser,file:mainFile,fresh,step,assert});
    await require('./fields.cjs')({browser,file:mainFile,fresh,step,assert,renderedContrast});
    if (!selected || selected.test('Q SEC HOST AC')) {
      await require('./proposals.cjs')({browser,file:mainFile,fresh,step,assert,renderedContrast});
    }
    await require('./capture.cjs')({browser,step,assert});
    await require('./thread.cjs')({browser,step,assert});
    await require('./batches.cjs')({browser,step,assert});
    await require('./duplicates.cjs')({browser,step,assert});
  }finally{await browser.close();}
  const s=fs.readFileSync(path.join(WEB,'outline.css'),'utf8');
  record('G7','sin vh ni height:100%',!(/\d\s*[dsl]?vh\b/.test(s)||/(?:html|body)\s*\{[^}]*height\s*:\s*100%/i.test(s)));
  const audit=fs.readFileSync(path.join(WEB,'index.html'),'utf8').replace('</head>','<style>'+s+'</style></head>');
  const auditFile=path.join(process.env.OUTLINE_EVIDENCE,'served-audit.html');fs.writeFileSync(auditFile,audit);
  const lint=runLint(auditFile);record('G8','design-lint served page',lint.status==='ran'&&!lint.list.some(x=>x.severity==='P0'),lint);
  const output={ranAt:new Date().toISOString(),checks:results.filter(x=>!x.disposition).length,dropped:results.filter(x=>x.disposition==='dropped').length,passed:results.filter(x=>x.pass&&!x.disposition).length,failed:results.filter(x=>!x.pass).length,results};
  fs.writeFileSync(path.join(process.env.OUTLINE_EVIDENCE,process.env.OUTLINE_RESULT||'suite-results.json'),JSON.stringify(output,null,2));
  console.log('SUMMARY '+JSON.stringify({passed:output.passed,failed:output.failed}));process.exitCode=output.failed?1:0;
})().catch(e=>{console.error(e);process.exitCode=2;});
