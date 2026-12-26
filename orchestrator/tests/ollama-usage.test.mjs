// Run the template's real renderer with no network or dashboard state.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { JSDOM } from 'jsdom';

const html = readFileSync(new URL('../dashboard/templates/index.html', import.meta.url), 'utf8');
function section(start, end) {
    const from = html.indexOf(start), to = html.indexOf(end, from);
    assert.ok(from >= 0 && to > from, start);
    return html.slice(from, to);
}
const render = runInNewContext([
    section('function fmtTok(', 'function renderClaudeCard('),
    section('function renderOllamaCard(', 'let __lastUsage'),
    'renderOllamaCard',
].join('\n'), { ollamaRefreshing: false, ollamaRefreshError: null, escapeHtml: String });

test('the usage shortcut and explicit tab URLs open the intended workspace', () => {
    const init = section('const _params = new URLSearchParams(location.search);\n        const _initialTab', 'switchTab(_initialTab);');
    const routes = section('const ROUTE_TABS =', 'function routeFromUrl()');
    for (const [path, expected] of [['/usage', 'usage'], ['/?tab=usage', 'usage'],
        ['/usage?tab=board', 'board'], ['/?tab=unknown', 'today']]) {
        const location = new URL(path, 'http://localhost');
        let written;
        const history = {replaceState: (_state, _title, url) => { written = url; }};
        const tab = runInNewContext(routes + init + 'setTabUrl(_initialTab, false); _initialTab',
            {location, history, window: {URL_ROUTING: true}, URL, URLSearchParams});
        assert.equal(tab, expected);
        assert.equal(written.searchParams.get('tab') || 'today', expected);
        assert.equal(written.pathname, '/');
    }
});

function card(capacity, count) {
    const dom = JSDOM.fragment(render({
        capacity, usage_24h: {request_count: count}, key_present: true,
    }));
    assert.ok(dom.querySelector('button[onclick="refreshOllamaUsage()"]'));
    assert.doesNotMatch(dom.textContent, /scrap|proxy|free tier|undefined|NaN/i);
    return dom.textContent.replace(/\s+/g, ' ');
}

test('Ollama quota and 24h count render without any local history', () => {
    const text = card({
        source: 'ollama_api', session: {pct: 0},
        weekly: {pct: 42.3, resets_at: '2027-01-01T10:00:00Z'},
    }, 37);
    assert.match(text, /\b0%/);
    assert.match(text, /42\.3%/);
    assert.match(text, /reset/i);
    assert.match(text, /\b37\b/);
    assert.match(text, /24\s*h/i);
});

test('an unknown balance is not rendered as zero percent', () => {
    const text = card({
        source: 'unavailable', session: {pct: null}, weekly: {pct: null},
    }, 0);
    assert.doesNotMatch(text, /\d%/);
    assert.match(text, /unavailable/i);
    assert.match(text, /\b0\b/);
    assert.match(text, /24\s*h/i);
});
