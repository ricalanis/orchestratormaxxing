/* Production browser-session contract: no token bootstrap or mutation replay. */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const dir = path.dirname(fileURLToPath(import.meta.url));
const source = readFileSync(
  path.join(dir, '..', 'dashboard', 'static', 'auth-injector.js'), 'utf8');

function boot(handler) {
  const dom = new JSDOM('<!doctype html><body></body>',
    { url: 'https://hermes.test/?tab=today', runScripts: 'outside-only' });
  dom.window.Headers = globalThis.Headers;
  dom.window.fetch = handler;
  dom.window.eval(source);
  return dom;
}

test('same-origin mutations send cookies and CSRF while preserving request data', async () => {
  const calls = [];
  const dom = boot(async (input, init) => {
    calls.push({ input, init });
    return { status: 204 };
  });
  const original = { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: '{"x":1}' };
  await dom.window.fetch('/api/tasks/example', original);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.credentials, 'same-origin');
  assert.equal(calls[0].init.headers.get('X-Hermes-CSRF'), '1');
  assert.equal(calls[0].init.headers.get('Content-Type'), 'application/json');
  assert.equal(calls[0].init.headers.get('Authorization'), null);
  assert.equal(calls[0].init.body, original.body);
  assert.equal(original.credentials, undefined);
});

test('401 mutations show one non-blocking sign-in link without replay or HTML fetch', async () => {
  let calls = 0;
  const dom = boot(async () => { calls++; return { status: 401 }; });
  const response = await dom.window.fetch('/api/day-plan', { method: 'POST' });
  await dom.window.fetch('/api/day-plan', { method: 'POST' });
  assert.equal(response.status, 401);
  assert.equal(calls, 2);
  assert.equal(dom.window.document.querySelectorAll('#hermes-login-notice').length, 1);
  const notice = dom.window.document.querySelector('#hermes-login-notice');
  assert.equal(notice.getAttribute('role'), 'status');
  assert.equal(notice.querySelector('a').getAttribute('href'), '/login');
  assert.equal(dom.window.document.querySelector('dialog'), null);
});

test('explicit caller authorization is preserved', async () => {
  const dom = boot(async (input, init) => {
    assert.equal(init.headers.get('Authorization'), 'Bearer caller-fixture');
    assert.equal(init.headers.get('X-Hermes-CSRF'), '1');
    return { status: 204 };
  });
  await dom.window.fetch('/api/day-plan', {
    method: 'POST', headers: { Authorization: 'Bearer caller-fixture' },
  });
});

test('GETs send cookies without CSRF or a mutation sign-in notice', async () => {
  const dom = boot(async (input, init) => {
    assert.equal(init.credentials, 'same-origin');
    assert.equal(new Headers(init.headers).has('X-Hermes-CSRF'), false);
    return { status: 401 };
  });
  await dom.window.fetch('/api/personal/okrs');
  assert.equal(dom.window.document.querySelector('#hermes-login-notice'), null);
});

test('cross-origin mutations retain caller options without adding credentials or CSRF', async () => {
  const original = { method: 'POST' };
  const dom = boot(async (input, init) => {
    assert.equal(init, original);
    return { status: 401 };
  });
  await dom.window.fetch('https://example.test/api/write', original);
  assert.equal(dom.window.document.querySelector('#hermes-login-notice'), null);
});

test('Request inputs retain their headers and method', async () => {
  const dom = boot(async (input, init) => {
    assert.equal(input.method, 'DELETE');
    assert.equal(init.headers.get('X-Fixture'), 'kept');
    assert.equal(init.headers.get('X-Hermes-CSRF'), '1');
    assert.equal(init.credentials, 'same-origin');
    return { status: 204 };
  });
  await dom.window.fetch(new Request('https://hermes.test/api/tasks/example', {
    method: 'DELETE', headers: { 'X-Fixture': 'kept' },
  }));
});

test('legacy sensitive-read helpers use the session without consulting a token meta tag', () => {
  const template = readFileSync(path.join(dir, '..', 'dashboard', 'templates', 'index.html'), 'utf8');
  const dom = boot(async () => ({ status: 204 }));
  for (const name of ['sugAuthHeaders', 'okrsAuthHeaders']) {
    const helper = template.match(new RegExp(`function ${name}\\(\\) \\{[^}]*\\}[^}]*\\}`))[0];
    dom.window.eval(helper);
    assert.equal(JSON.stringify(dom.window[name]()), '{}');
  }
});
