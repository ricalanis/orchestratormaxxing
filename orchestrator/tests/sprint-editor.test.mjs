import {createRequire} from 'node:module';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {JSDOM} from 'jsdom';
const require = createRequire(import.meta.url);
const {moveTask, reconcile, terminal, orderTasks, createHistory, historyShortcut} = require('../dashboard/static/sprint-editor/editor.js');
const groups = [{id: 'a', name: 'Data', task_ids: ['one', 'two', 'done']},
  {id: 'b', name: 'Desktop', task_ids: []}];

test('moving a task preserves hidden finished tasks and the original input', () => {
  const result = moveTask(groups, 'two', 'b', Infinity);
  assert.deepEqual(result[0].task_ids, ['one', 'done']);
  assert.deepEqual(result[1].task_ids, ['two']);
  assert.deepEqual(groups[0].task_ids, ['one', 'two', 'done']);
});
test('keyboard movement moves one position and preserves exact membership', () => {
  assert.deepEqual(moveTask(groups, 'two', 'a', 0)[0].task_ids, ['two', 'one', 'done']);
  assert.deepEqual(moveTask(groups, 'one', 'a', 1)[0].task_ids, ['two', 'one', 'done']);
  assert.deepEqual(moveTask(groups, 'missing', 'b', 0), groups);
});
test('reconciliation keeps custom headings, drops departed IDs, adds new canonical tasks once', () => {
  const result = reconcile(groups, [{id: 'two'}, {id: 'new', project_id: 'data', project_name: 'Data'}]);
  assert.equal(result[0].name, 'Data');
  assert.deepEqual(result[0].task_ids, ['two']);
  assert.deepEqual(result[2], {id: 'project:data', name: 'Data', task_ids: ['new']});
  assert.equal(result.flatMap(group => group.task_ids).length, 2);
});
test('review and blocked remain open while terminal outcomes stay distinct', () => {
  for (const status of ['ready', 'review', 'blocked', 'in_progress']) assert.equal(terminal({status}), false);
  for (const status of ['done', 'rejected', 'cancelled']) assert.equal(terminal({status}), true);
});

test('undo and redo advance only after successful replay and a new edit clears redo', () => {
  const history = createHistory(2);
  history.record({label: 'first'});
  history.record({label: 'second'});
  assert.equal(history.peek('undo').label, 'second');
  assert.equal(history.peek('undo').label, 'second', 'a failed replay must leave the entry in place');
  history.commit('undo');
  assert.equal(history.peek('undo').label, 'first');
  assert.equal(history.peek('redo').label, 'second');
  history.commit('redo');
  assert.equal(history.peek('undo').label, 'second');
  history.commit('undo');
  history.record({label: 'replacement'});
  assert.equal(history.peek('redo'), undefined);
  history.record({label: 'third'});
  history.commit('undo'); history.commit('undo');
  assert.equal(history.peek('undo'), undefined, 'history is bounded');
  history.clear();
  assert.equal(history.peek('redo'), undefined);
});

test('standard Ctrl and Cmd history shortcuts, without stealing Alt or plain keys', () => {
  assert.equal(historyShortcut({key: 'z', ctrlKey: true}), 'undo');
  assert.equal(historyShortcut({key: 'z', metaKey: true}), 'undo');
  assert.equal(historyShortcut({key: 'Z', ctrlKey: true, shiftKey: true}), 'redo');
  assert.equal(historyShortcut({key: 'z', metaKey: true, shiftKey: true}), 'redo');
  assert.equal(historyShortcut({key: 'y', ctrlKey: true}), 'redo');
  assert.equal(historyShortcut({key: 'z', ctrlKey: true, altKey: true}), null);
  assert.equal(historyShortcut({key: 'z'}), null);
});

test('status order is stable, handles all statuses, and leaves the saved arrangement untouched', () => {
  const tasks = ['in_progress', 'ready', 'cancelled', 'blocked', 'backlog', 'blocked', 'review', 'in_progress', 'new_status', 'done', 'rejected']
    .map((status, id) => ({id, status}));
  const before = structuredClone(tasks);
  assert.deepEqual(orderTasks(tasks).map(task => task.id), [3, 5, 0, 7, 1, 4, 6, 8, 2, 9, 10]);
  assert.deepEqual(tasks, before);
});

test('focus clock accumulates only running time and keeps hours beyond one day', () => {
  const { elapsedFocusSeconds, formatFocusTime } = require('../dashboard/static/sprint-editor/editor.js');
  assert.equal(elapsedFocusSeconds({elapsed_seconds: 45, running: true}, 1500), 46);
  assert.equal(elapsedFocusSeconds({elapsed_seconds: 45, running: false}, 60000), 45);
  assert.equal(elapsedFocusSeconds({elapsed_seconds: 45, running: true}, -1000), 45);
  assert.equal(formatFocusTime(0), '0:00:00');
  assert.equal(formatFocusTime(3661), '1:01:01');
  assert.equal(formatFocusTime(90061), '25:01:01');
});

test('timer snapshots reject older focus and time without rejecting a new focus after clock correction', () => {
  const { acceptsFocusTiming } = require('../dashboard/static/sprint-editor/editor.js');
  const snapshot = (revision, sampled_at) => ({current_focus: {revision}, focus_timing: {sampled_at}});
  assert.equal(acceptsFocusTiming(null, snapshot(1, 100)), true);
  assert.equal(acceptsFocusTiming(snapshot(2, 100), snapshot(1, 200)), false);
  assert.equal(acceptsFocusTiming(snapshot(2, 100), snapshot(2, 99)), false);
  assert.equal(acceptsFocusTiming(snapshot(2, 100), snapshot(2, 105)), true);
  assert.equal(acceptsFocusTiming(snapshot(2, 100), snapshot(3, 90)), true);
});

test('focus timer ticks and external pauses preserve an edited title node', async () => {
  const html = readFileSync(new URL('../dashboard/templates/sprint-editor.html', import.meta.url), 'utf8');
  const script = readFileSync(new URL('../dashboard/static/sprint-editor/editor.js', import.meta.url), 'utf8');
  const dom = new JSDOM(html, {url: 'http://hermes.test/', runScripts: 'outside-only', pretendToBeVisual: true});
  const {window} = dom;
  try {
    let clock = 0, nextTimer = 0;
    const timers = new Map();
    window.setInterval = (callback, delay) => { timers.set(++nextTimer, {callback, delay}); return nextTimer; };
    window.clearInterval = id => timers.delete(id);
    Object.defineProperty(window.performance, 'now', {value: () => clock});
    window.HermesT3 = {taskThreadUrl: () => null};
    const snapshot = {
      cycle: {id: 'sprint', name: 'Sprint', start_date: 100, end_date: 1000},
      tasks: [{id: 'task', title: 'Original', status: 'ready'}],
      groups: [{id: 'topic', name: 'Topic', task_ids: ['task']}], revision: 0,
      current_focus: {tasks: [{task_id: 'task', title: 'Original'}], revision: 1},
      focus_timing: {sampled_at: 100, tasks: {task: {elapsed_seconds: 30, running: true}}},
    };
    window.fetch = async url => ({ok: true, json: async () => url === '/api/sprint-editor' ? snapshot : {
      sprint_id: 'sprint', current_focus: {tasks: [], revision: 2},
      focus_timing: {sampled_at: 105, tasks: {task: {elapsed_seconds: 35, running: false}}},
    }});
    const changed = predicate => new Promise(resolve => {
      const observer = new window.MutationObserver(() => {
        if (predicate()) { observer.disconnect(); resolve(); }
      });
      observer.observe(window.document.body, {subtree: true, childList: true, characterData: true});
    });
    const mounted = changed(() => window.document.querySelector('.focus-time')?.textContent === '0:00:30');
    window.eval(script);
    await mounted;
    const title = window.document.querySelector('.task-title');
    title.value = 'Unsaved title';
    title.dispatchEvent(new window.Event('input', {bubbles: true}));
    clock = 1000;
    [...timers.values()].find(timer => timer.delay === 1000).callback();
    assert.equal(window.document.querySelector('.focus-time').textContent, '0:00:31');
    const paused = changed(() => window.document.querySelector('.focus-time')?.textContent === '0:00:35');
    [...timers.values()].find(timer => timer.delay === 15000).callback();
    await paused;
    assert.equal(window.document.querySelector('.task-title'), title);
    assert.equal(title.value, 'Unsaved title');
    assert.equal([...timers.values()].some(timer => timer.delay === 1000), false);
  } finally {
    window.close();
  }
});
