/* Field row of an open block (addendum 24): properties first, then actions; no orphan control,
 * one control height, targets, contrast and keyboard. Invented data through the fake host only. */
'use strict';
const CONTROLS = '.flds .fv, .flds .fbtn';
const ORDER = ['status', 'due', 'pick-topic', 'pick-project', 'focus', 'star', 'move'];

module.exports = async function runFields({ browser, file, fresh, step, assert, renderedContrast }) {
  const settle = (page) => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  /* Change one task (by page id) or the context in the fake host, then let the page re-read it. */
  const patch = async (page, id, fields, ctxFields) => {
    await page.evaluate(([tid, f, cf]) => {
      for (const c of window.__host.states) {
        if (cf && tid.startsWith(c.id + '::')) Object.assign(c, cf);
        for (const t of Object.values(c.horizons).flat()) if (c.id + '::' + t.id === tid || t.id === tid) Object.assign(t, f || {});
        c.version++;
      }
      document.dispatchEvent(new Event('visibilitychange'));
    }, [id, fields, ctxFields]);
    await page.waitForTimeout(150); await settle(page);
  };
  const openBlock = async (page, cid) => {
    await page.click('.tabs [data-h="week"]');
    const id = await page.$eval(`.ctx[data-ctx="${cid}"] .row`, (r) => r.dataset.id);
    await page.click(`.row[data-id="${id}"] .meta`, { position: { x: 1, y: 5 } });
    await page.waitForSelector(`.blk[data-block="${id}"] .flds`);
    return id;
  };
  /* One layout sample: controls grouped into lines by their top edge. */
  const sample = (page) => page.evaluate((sel) => {
    const blk = document.querySelector('.blk .flds').closest('.blk').getBoundingClientRect();
    const els = [...document.querySelectorAll(sel)].map((e) => ({ act: e.dataset.act, r: e.getBoundingClientRect() }));
    const lines = [];
    for (const e of els.sort((a, b) => a.r.top - b.r.top)) {
      const l = lines.find((x) => Math.abs(x.top - e.r.top) < 4);
      if (l) l.n++; else lines.push({ top: e.r.top, n: 1 });
    }
    return {
      perLine: lines.map((l) => l.n), heights: [...new Set(els.map((e) => Math.round(e.r.height)))],
      minW: Math.min(...els.map((e) => e.r.width)), minH: Math.min(...els.map((e) => e.r.height)),
      outside: els.filter((e) => e.r.right > blk.right + 0.5 || e.r.left < blk.left - 0.5).map((e) => e.act),
      overflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  }, CONTROLS);

  const sweep = [];
  await step('K1', 'fila de campos sin control huérfano de 360 a 1200 (paso 20), con y sin topics', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 560 });
    // Longest action labels: focus and star set on the work task.
    const work = await openBlock(page, 'work');
    for (const a of ['focus', 'star']) if (await page.getAttribute(`.blk[data-block="${work}"] [data-act="${a}"]`, 'aria-pressed') !== 'true') await page.click(`.blk[data-block="${work}"] [data-act="${a}"]`);
    for (const cid of ['work', 'personal']) {
      if (cid === 'personal') { await page.setViewportSize({ width: 560, height: 900 }); await settle(page); await openBlock(page, cid); }
      for (let w = 360; w <= 1200; w += 20) {
        await page.setViewportSize({ width: w, height: 900 }); await settle(page);
        sweep.push({ cid, w, ...(await sample(page)) });
      }
    }
    await ctx.close();
    const orphan = sweep.filter((s) => s.perLine.length > 1 && s.perLine.some((n) => n === 1) && !s.perLine.every((n) => n === 1));
    return { pass: orphan.length === 0 && log.pageErrors === 0, detail: { samples: sweep.length, layouts: [...new Set(sweep.map((s) => `${s.cid}:${s.perLine.join('+')}`))].join(' '), ...(orphan.length ? { orphanAt: orphan.slice(0, 4).map((s) => `${s.cid}@${s.w}:${s.perLine.join('+')}`).join(' ') } : {}) } };
  });

  await step('K2', 'fila de campos: una sola altura, áreas >= 24 x 24, dentro del bloque, sin desbordar, de 360 a 1200', async () => {
    assert(sweep.length, 'K1 sweep missing');
    const heights = [...new Set(sweep.flatMap((s) => s.heights))];
    const bad = sweep.filter((s) => s.minW < 24 || s.minH < 24 || s.outside.length || s.overflow);
    return { pass: heights.length === 1 && bad.length === 0, detail: { heights: heights.join(','), minSide: Math.round(Math.min(...sweep.map((s) => Math.min(s.minW, s.minH)))), ...(bad.length ? { badAt: bad.slice(0, 4).map((s) => `${s.cid}@${s.w}:${s.outside.join('/')}${s.overflow ? ' overflow' : ''}`).join(' ') } : {}) } };
  });

  await step('K3', 'contraste >= 3:1 de la fila de campos en reposo, claro y oscuro: etiqueta, valor, vacío, acción, solo lectura', async () => {
    const rows = [];
    let hidden = true;
    for (const scheme of ['light', 'dark']) {
      const { ctx, page, log } = await fresh(browser, file, { width: 560, scheme });
      const id = await openBlock(page, 'work');
      await patch(page, id, { topic_id: null, due_date: null, focused: false, starred: true });
      const b = `.blk[data-block="${id}"]`;
      await page.mouse.move(1, 1); await page.evaluate(() => document.activeElement && document.activeElement.blur()); await settle(page);
      rows.push({ scheme, what: 'etiqueta', ...(await renderedContrast(page, `${b} .flab`)) });
      rows.push({ scheme, what: 'valor', ...(await renderedContrast(page, `${b} [data-act="status"]`)) });
      rows.push({ scheme, what: 'Sin topic', ...(await renderedContrast(page, `${b} [data-act="pick-topic"]`)) });
      rows.push({ scheme, what: 'Sin fecha', ...(await renderedContrast(page, `${b} .fe`)) });
      rows.push({ scheme, what: 'acción', ...(await renderedContrast(page, `${b} [data-act="focus"]`)) });
      rows.push({ scheme, what: 'acción pulsada', ...(await renderedContrast(page, `${b} [data-act="star"]`)) });
      // The empty date's own placeholder is hidden behind "Sin fecha" at rest.
      hidden = hidden && await page.$eval(`${b} [data-act="due"]`, (e) => /rgba\(0, 0, 0, 0\)|transparent/.test(getComputedStyle(e).color));
      await patch(page, id, null, { can_write: false });
      await page.waitForSelector('.ctx[data-ctx="work"] .access-line');
      if (!(await page.$(`${b} .flds`))) await openBlock(page, 'work');
      await page.mouse.move(1, 1); await settle(page);
      const off = await page.$eval(`${b} [data-act="status"]`, (e) => e.disabled);
      assert(off, 'read-only status not disabled');
      rows.push({ scheme, what: 'valor solo lectura', ...(await renderedContrast(page, `${b} [data-act="status"]`)) });
      rows.push({ scheme, what: 'Sin fecha solo lectura', ...(await renderedContrast(page, `${b} .fe`)) });
      rows.push({ scheme, what: 'acción solo lectura', ...(await renderedContrast(page, `${b} [data-act="focus"]`)) });
      if (log.pageErrors) rows.push({ scheme, what: 'errores', ratio: 0, visible: true });
      await ctx.close();
    }
    const bad = rows.filter((r) => !r.visible || r.ratio < 3);
    return { pass: bad.length === 0 && hidden, detail: { measured: rows.length, min: Math.min(...rows.map((r) => r.ratio)), placeholderHidden: hidden, table: rows.map((r) => `${r.scheme}/${r.what}:${r.ratio}`).join(' ') } };
  });

  await step('K4', 'teclado: orden de tabulación, anillo de foco de la página, estado, fecha (poner y quitar), topic, proyecto, foco, estrella, mover', async () => {
    const { ctx, page, log } = await fresh(browser, file, { width: 560 });
    const id = await openBlock(page, 'work');
    await patch(page, id, { due_date: null, focused: false, starred: false, status: 'ready' });
    const b = `.blk[data-block="${id}"]`;
    const host = () => page.evaluate((tid) => { for (const c of window.__host.states) for (const t of Object.values(c.horizons).flat()) if (c.id + '::' + t.id === tid || t.id === tid) return { status: t.status, due: t.due_date, focused: t.focused, starred: t.starred }; return null; }, id);
    // Tab order and the ring, from the status select to the last action.
    await page.focus(`${b} [data-act="status"]`);
    const seen = [], rings = [];
    for (let i = 0; i < 14; i++) {
      const a = await page.evaluate(() => { const e = document.activeElement; const cs = getComputedStyle(e); return { act: e.dataset.act || null, inRow: !!e.closest('.flds'), ring: `${cs.outlineStyle} ${cs.outlineWidth}` }; });
      if (!a.inRow) break;
      if (seen[seen.length - 1] !== a.act) { seen.push(a.act); rings.push(a.ring); }
      await page.keyboard.press('Tab');
    }
    assert(JSON.stringify(seen) === JSON.stringify(ORDER), 'tab order ' + seen.join(','));
    assert(rings.slice(1).every((r) => r === 'solid 2px'), 'focus ring ' + rings.join('|'));
    // Status by keyboard.
    const s0 = (await host()).status;
    await page.focus(`${b} [data-act="status"]`); await page.keyboard.press('ArrowDown'); await page.waitForTimeout(100);
    const s1 = (await host()).status;
    assert(s1 && s1 !== s0, 'status not changed by keyboard');
    // Date typed in the locale's field order, then cleared.
    const digits = await page.evaluate(() => new Intl.DateTimeFormat(navigator.language).formatToParts(new Date(2026, 10, 20)).filter((p) => ['day', 'month', 'year'].includes(p.type)).map((p) => ({ day: '20', month: '11', year: '2026' })[p.type]).join(''));
    await page.focus(`${b} [data-act="due"]`); await page.keyboard.type(digits); await page.waitForTimeout(100);
    const typing = (await host()).due;
    await page.keyboard.press('Enter'); await page.waitForTimeout(100);
    const d1 = (await host()).due;
    const dueWrites = await page.evaluate(() => window.__host.calls.filter((c) => c.body && 'due_date' in c.body).map((c) => c.body.due_date));
    assert(!typing, 'date saved while still typing: ' + typing);
    assert(String(d1).slice(0, 10) === '2026-11-20' && dueWrites.length === 1, 'date not set by keyboard: ' + d1 + ' writes ' + dueWrites.join(','));
    const isDate = await page.$eval(`${b} [data-act="due"]`, (e) => e.type === 'date' && typeof e.showPicker === 'function' && getComputedStyle(e).pointerEvents !== 'none');
    await page.focus(`${b} [data-act="due"]`);
    await page.keyboard.press('Backspace'); await page.keyboard.press('Enter'); await page.waitForTimeout(100);
    const d2 = (await host()).due;
    assert(!d2, 'date not cleared by keyboard: ' + d2);
    assert(await page.$(`${b} .fd.is-empty`), 'cleared date does not show "Sin fecha"');
    // The system picker sets the value without key presses: saved at once, as before.
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await page.$eval(`${b} [data-act="due"]`, (e) => { e.value = '2026-12-01'; e.dispatchEvent(new Event('change', { bubbles: true })); });
    await page.waitForTimeout(100);
    assert(String((await host()).due).slice(0, 10) === '2026-12-01', 'picker-set date not saved at once');
    // Pickers, focus, star and move from the keyboard.
    const pops = {};
    for (const a of ['pick-topic', 'pick-project', 'move']) {
      await page.focus(`${b} [data-act="${a}"]`); await page.keyboard.press('Enter');
      pops[a] = !!(await page.$('.pop'));
      await page.keyboard.press('Escape'); if (await page.$('.pop')) await page.keyboard.press('Escape');
    }
    assert(Object.values(pops).every(Boolean), 'picker not opened: ' + JSON.stringify(pops));
    await page.focus(`${b} [data-act="focus"]`); await page.keyboard.press('Space'); await page.waitForTimeout(100);
    await page.focus(`${b} [data-act="star"]`); await page.keyboard.press('Enter'); await page.waitForTimeout(100);
    const after = await host();
    assert(after.focused === true && after.starred === true, 'focus/star not toggled by keyboard');
    await ctx.close();
    return { pass: isDate && log.console === 0 && log.pageErrors === 0, detail: { order: seen.join('>'), dateField: isDate, dateWrites: 3, pickers: Object.keys(pops).length } };
  });
};
