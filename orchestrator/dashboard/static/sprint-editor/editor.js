/* The outline owns arrangement; Hermes owns task content and workflow. */
(function (root) {
  'use strict';
  const terminal = task => ['done', 'rejected', 'cancelled'].includes(task.status);
  const statusRank = task => terminal(task) ? 3 : task.status === 'blocked' ? 0 : task.status === 'in_progress' ? 1 : 2;
  const orderTasks = tasks => [...tasks].sort((a, b) => statusRank(a) - statusRank(b));
  const clone = value => JSON.parse(JSON.stringify(value));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  function elapsedFocusSeconds(timing, elapsedMs) {
    return (timing?.elapsed_seconds || 0) + (timing?.running ? Math.floor(Math.max(0, elapsedMs) / 1000) : 0);
  }
  function formatFocusTime(seconds) {
    const value = Math.max(0, Math.floor(seconds));
    return `${Math.floor(value / 3600)}:${String(Math.floor(value / 60) % 60).padStart(2, '0')}:${String(value % 60).padStart(2, '0')}`;
  }
  function acceptsFocusTiming(current, incoming) {
    if (!incoming?.focus_timing || !incoming.current_focus) return false;
    if (!current) return true;
    const revision = incoming.current_focus.revision - current.current_focus.revision;
    return revision > 0 || (revision === 0 && incoming.focus_timing.sampled_at >= current.focus_timing.sampled_at);
  }
  function createHistory(limit = 50) {
    const undo = [], redo = [];
    return {
      record(entry) { undo.push(clone(entry)); if (undo.length > limit) undo.shift(); redo.length = 0; },
      peek(direction) { return (direction === 'undo' ? undo : redo).at(-1); },
      commit(direction) {
        const source = direction === 'undo' ? undo : redo;
        const target = direction === 'undo' ? redo : undo;
        if (source.length) target.push(source.pop());
      },
      clear() { undo.length = 0; redo.length = 0; },
    };
  }
  function historyShortcut(event) {
    if (event.altKey || event.isComposing || event.repeat || !(event.ctrlKey || event.metaKey)) return null;
    const key = (event.key || '').toLowerCase();
    if (key === 'z') return event.shiftKey ? 'redo' : 'undo';
    if (key === 'y' && event.ctrlKey) return 'redo';
    return null;
  }
  function moveTask(groups, taskId, targetId, index) {
    const result = clone(groups);
    const target = result.find(group => group.id === targetId);
    if (!target || !result.some(group => group.task_ids.includes(taskId))) return result;
    for (const group of result) group.task_ids = group.task_ids.filter(id => id !== taskId);
    target.task_ids.splice(Math.max(0, Math.min(index, target.task_ids.length)), 0, taskId);
    return result;
  }
  function reconcile(groups, tasks) {
    const ids = new Set(tasks.map(task => task.id)), seen = new Set();
    const result = clone(groups).map(group => ({...group, task_ids: group.task_ids.filter(id => {
      if (!ids.has(id) || seen.has(id)) return false;
      seen.add(id); return true;
    })}));
    for (const task of tasks) {
      if (seen.has(task.id)) continue;
      const id = 'project:' + (task.project_id || 'other');
      let group = result.find(item => item.id === id);
      if (!group) { group = {id, name: task.project_name || 'Other work', task_ids: []}; result.push(group); }
      group.task_ids.push(task.id); seen.add(task.id);
    }
    return result;
  }
  const api = {moveTask, reconcile, terminal, orderTasks, createHistory, historyShortcut, elapsedFocusSeconds, formatFocusTime, acceptsFocusTiming};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (!root.document) return;
  root.SprintEditor = api;
  const $ = selector => document.querySelector(selector);
  let state = null, busy = 0, failure = null, showFinished = false, sortables = [];
  let refreshVersion = 0, focusSaving = false, focusError = null;
  let focusSnapshot = null, focusReceivedAt = 0, focusTicker = null, timingPending = 0;
  const focusTimers = new Map();
  let chain = Promise.resolve(), composeMode = 'task', creationKey = null;
  let creating = false, replaying = false;
  let savedGroups = [], nativeHistoryField = null;
  const actionHistory = createHistory();
  let infoTask = null, infoRequest = 0, ignoreRowClickUntil = 0;
  const taskDetails = new Map();
  // Quick comments from the row menu: posted blindly, without loading history.
  const quickComments = new Map();
  const infoDirty = () => [...taskDetails.values()].some(detail =>
    detail.comment.length || detail.context !== (detail.task.body || ''));
  let localChange = false;
  const collapsed = new Set();
  const drafts = new Map();
  const statusNames = {backlog: 'Backlog', ready: 'Ready', in_progress: 'In progress',
    blocked: 'Blocked', review: 'In review', done: 'Done', rejected: 'Rejected', cancelled: 'Cancelled'};

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(text, label, action, className = 'icon-button') {
    const node = element('button', className, text);
    node.type = 'button'; node.setAttribute('aria-label', label);
    node.dataset.mutate = ''; node.onclick = action;
    return node;
  }
  async function request(url, options = {}) {
    const response = await fetch(url, {cache: 'no-store', ...options,
      headers: {'Content-Type': 'application/json', ...options.headers}});
    let data;
    try { data = await response.json(); } catch (_) { data = {}; }
    if (!response.ok) {
      const error = new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${response.status}).`);
      error.status = response.status; throw error;
    }
    return data;
  }
  function renderFocusTimers() {
    const elapsedMs = performance.now() - focusReceivedAt;
    const focused = new Set(state?.current_focus?.tasks.map(task => task.task_id) || []);
    let running = false;
    for (const [taskId, node] of focusTimers) {
      const timing = focusSnapshot?.focus_timing.tasks[taskId];
      const active = Boolean(timing?.running && focused.has(taskId));
      running ||= active;
      const label = formatFocusTime(elapsedFocusSeconds(timing && {...timing, running: active}, elapsedMs));
      if (node.textContent !== label) node.textContent = label;
      node.dataset.running = String(active);
    }
    if (!document.hidden && running && focusTicker === null) focusTicker = setInterval(renderFocusTimers, 1000);
    if ((document.hidden || !running) && focusTicker !== null) {
      clearInterval(focusTicker); focusTicker = null;
    }
  }
  function mergeFocusTiming(incoming) {
    if (acceptsFocusTiming(focusSnapshot, incoming)) {
      focusSnapshot = {current_focus: incoming.current_focus, focus_timing: incoming.focus_timing};
      focusReceivedAt = performance.now();
    }
    if (focusSnapshot) {
      state.current_focus = focusSnapshot.current_focus;
      state.focus_timing = focusSnapshot.focus_timing;
    }
  }
  async function refreshFocusTiming(force = false) {
    if (!state || (timingPending && !force)) return;
    const version = ++refreshVersion, sprintId = state.cycle?.id || null;
    timingPending = version;
    try {
      const data = await request('/api/sprint-editor/focus-time');
      if (version !== refreshVersion || sprintId !== data.sprint_id) return;
      mergeFocusTiming(data); focusError = null; renderFocus();
    } catch (_) {
      if (version !== refreshVersion) return;
      focusError = 'Timer sync unavailable. Showing the last confirmed focus time.';
      renderFocus();
    } finally { if (timingPending === version) timingPending = 0; }
  }
  function renderFocus() {
    const focus = state?.current_focus;
    $('#current-focus-title').textContent = focusSaving ? 'Saving…' : focus?.tasks.map(task => task.title).join(', ') || 'None selected';
    $('#current-focus-error').textContent = focusError || '';
    $('#clear-focus').disabled = focusSaving || !focus?.tasks.length;
    document.querySelectorAll('[data-focus-task]').forEach(control => {
      control.setAttribute('aria-checked', String(focus?.tasks.some(task => task.task_id === control.dataset.focusTask) ?? false));
      control.disabled = focusSaving || !focus;
    });
    renderFocusTimers();
  }
  async function selectFocus(taskId, focused = false) {
    if (focusSaving || !state?.current_focus) return;
    ++refreshVersion;
    focusSaving = true; focusError = null; renderFocus();
    try {
      state.current_focus = await request('/api/v1/current-focus', {method: 'PUT',
        body: JSON.stringify({task_id: taskId, focused, revision: state.current_focus.revision})});
      await refreshFocusTiming(true);
    } catch (error) {
      focusError = error.message;
      if (error.status === 409) {
        try { await refreshFocusTiming(true); } catch (_) {}
      }
    } finally { focusSaving = false; renderFocus(); }
  }
  function indicator() {
    const label = $('#save-state');
    label.textContent = failure ? 'Unsaved changes' : busy ? 'Saving…' : drafts.size || infoDirty() ? 'Editing…' : 'Saved to Hermes';
    label.dataset.state = failure ? 'error' : busy ? 'loading' : 'saved';
    $('#error').hidden = !failure;
    if (failure) {
      $('#error-text').textContent = failure.error.message + ' Your draft is still here.';
      $('#retry').textContent = failure.historyDirection ? 'Retry ' + failure.historyDirection
        : failure.error.status === 409 ? 'Reapply draft' : 'Retry save';
    }
    document.querySelectorAll('[data-mutate]').forEach(node => {
      node.disabled = Boolean(failure || replaying || !state?.cycle || (busy && !node.hasAttribute('data-task-status')));
    });
    sortables.forEach(sortable => sortable.option('disabled', Boolean(busy || failure || $('#search').value)));
    for (const direction of ['undo', 'redo']) {
      const control = $('#' + direction), entry = actionHistory.peek(direction);
      if (!control) continue;
      control.disabled = Boolean(!entry || busy || failure || creating || drafts.size || infoDirty() || !state?.cycle);
      const name = direction === 'undo' ? 'Undo' : 'Redo';
      control.title = name + (entry ? ': ' + entry.label : '');
      control.setAttribute('aria-label', control.title);
    }
  }
  function write(action, success, historyEntry = null, historyDirection = null) {
    refreshVersion++; // A pending refresh must not replace this newer edit.
    if (historyDirection) replaying = true;
    busy++; localChange = true; indicator();
    const operation = async () => {
      if (failure) return; // Keep queued drafts visible until the failed save is resolved.
      try {
        const entry = typeof historyEntry === 'function' ? historyEntry() : historyEntry;
        const result = await action();
        success(result); localChange = false;
        if (entry && !same(entry.before, entry.after)) actionHistory.record(entry);
      } catch (error) { failure = {error, historyDirection,
        retry: () => write(action, success, historyEntry, historyDirection)}; }
      finally { indicator(); }
    };
    chain = chain.then(operation).finally(() => {
      busy--; if (historyDirection) replaying = false; indicator();
    });
    return chain;
  }
  function layoutSave(label = 'Arrange tasks', historyEntry = null) {
    const groups = clone(state.groups), sprintId = state.cycle.id;
    const entry = historyEntry || {kind: 'layout', label, cycleId: sprintId,
      before: clone(savedGroups), after: groups};
    render();
    return write(async () => {
      // A lost response can mean the transaction committed. Observe before retry.
      const latest = await request('/api/sprint-editor');
      if (latest.cycle?.id !== sprintId) {
        const error = new Error('The sprint changed. Reload saved to open the active sprint.');
        error.status = 409; throw error;
      }
      if (latest.revision !== state.revision && JSON.stringify(latest.groups) === JSON.stringify(groups)) {
        return {revision: latest.revision};
      }
      return request('/api/sprint-editor/layout', {method: 'PUT', body: JSON.stringify({
        sprint_id: sprintId, revision: state.revision, groups})});
    }, result => { state.revision = result.revision; savedGroups = clone(groups); }, entry);
  }
  function conflict(message) {
    const error = new Error(message + ' Reload saved before trying again.');
    error.status = 409;
    return error;
  }
  function viewKey(data) {
    if (!data) return '';
    return JSON.stringify({cycle: data.cycle?.id, groups: data.groups,
      tasks: data.tasks.map(task => [task.id, task.title, task.status, task.assignee,
        task.project_id, task.due_date, task.body || '']).sort((a, b) => a[0].localeCompare(b[0]))});
  }
  function creationGuard(task) {
    return ['title', 'status', 'assignee', 'project_id'].map(key => task[key] ?? null);
  }
  async function putHistoryLayout(snapshot, groups) {
    if (same(snapshot.groups, groups)) return snapshot;
    const result = await request('/api/sprint-editor/layout', {method: 'PUT', body: JSON.stringify({
      sprint_id: snapshot.cycle.id, revision: snapshot.revision, groups})});
    return {...snapshot, groups, revision: result.revision};
  }
  async function replay(entry, direction) {
    let latest = await request('/api/sprint-editor');
    if (latest.cycle?.id !== entry.cycleId) throw conflict('The active sprint changed.');
    const undo = direction === 'undo';
    const from = undo ? entry.after : entry.before;
    const to = undo ? entry.before : entry.after;
    if (entry.kind === 'layout') {
      if (same(latest.groups, to)) return latest; // A prior response may have been lost.
      if (!same(latest.groups, from)) throw conflict('The outline changed outside this editor.');
      return putHistoryLayout(latest, to);
    }
    if (entry.kind === 'field') {
      const task = latest.tasks.find(item => item.id === entry.taskId);
      if (!task) throw conflict('This task is no longer in the sprint.');
      const current = entry.field === 'body' ? task.body || '' : task[entry.field];
      if (current === to) return latest;
      if (current !== from) throw conflict('This task changed outside this editor.');
      await request('/api/tasks/' + encodeURIComponent(entry.taskId), {
        method: 'PATCH', body: JSON.stringify({[entry.field]: to})});
      return request('/api/sprint-editor');
    }
    // Undoing creation returns the task to the backlog, never deletes it. Both
    // phases observe the server, so a retry can resume after a lost response.
    const detail = await request('/api/tasks/' + encodeURIComponent(entry.taskId));
    const task = detail.task;
    if (!task || !same(creationGuard(task), entry.guard)) throw conflict('The created task has changed.');
    if ((task.sprint_id ?? null) !== from && (task.sprint_id ?? null) !== to) {
      throw conflict('The created task moved to another sprint.');
    }
    const sourceGroups = undo ? entry.afterGroups : entry.beforeGroups;
    const targetGroups = undo ? entry.beforeGroups : entry.afterGroups;
    const compatible = snapshot => {
      const ids = entry.beforeGroups.flatMap(group => group.task_ids);
      if (snapshot.tasks.some(item => item.id === entry.taskId)) ids.push(entry.taskId);
      return same([...ids].sort(), snapshot.tasks.map(item => item.id).sort()) &&
        (same(snapshot.groups, reconcile(sourceGroups, snapshot.tasks)) ||
         same(snapshot.groups, reconcile(targetGroups, snapshot.tasks)));
    };
    if (!compatible(latest)) throw conflict('The sprint outline has changed.');
    if ((task.sprint_id ?? null) !== to) {
      await request('/api/tasks/' + encodeURIComponent(entry.taskId) + '/sprint', {
        method: 'PATCH', body: JSON.stringify({sprint_id: to})});
      latest = await request('/api/sprint-editor');
    }
    if (latest.cycle?.id !== entry.cycleId || !compatible(latest)) {
      throw conflict('The sprint outline changed during the save.');
    }
    return putHistoryLayout(latest, reconcile(targetGroups, latest.tasks));
  }
  function undoRedo(direction) {
    const entry = actionHistory.peek(direction);
    if (!entry || busy || creating || failure || drafts.size || infoDirty() || !state?.cycle) return;
    write(() => replay(entry, direction), latest => {
      state = latest; savedGroups = clone(latest.groups); nativeHistoryField = null;
      const detail = taskDetails.get(entry.taskId);
      if (detail && entry.field === 'body') {
        detail.task.body = latest.tasks.find(task => task.id === entry.taskId)?.body || '';
        detail.context = detail.task.body;
      }
      if (latest.cycle?.id === entry.cycleId) actionHistory.commit(direction);
      else actionHistory.clear();
      render();
    }, null, direction);
  }
  function resize(input) { input.style.height = 'auto'; input.style.height = input.scrollHeight + 'px'; }
  function titleSave(task, input) {
    const title = input.value.trim();
    if (title === task.title) { drafts.delete(task.id); indicator(); return; }
    if (!title) {
      input.setAttribute('aria-invalid', 'true');
      $('#save-state').textContent = 'A task needs a title';
      return;
    }
    input.removeAttribute('aria-invalid');
    write(() => request('/api/tasks/' + encodeURIComponent(task.id), {
      method: 'PATCH', body: JSON.stringify({title})}), () => {
      task.title = title;
      if (input.value.trim() === title) drafts.delete(task.id);
      input.setAttribute('aria-label', 'Task: ' + title);
    }, () => ({kind: 'field', label: 'Edit task title', cycleId: state.cycle.id,
      taskId: task.id, field: 'title', before: task.title, after: title}));
  }
  function statusSave(task, value, label = 'Change task status') {
    write(() => request('/api/tasks/' + encodeURIComponent(task.id), {
      method: 'PATCH', body: JSON.stringify({status: value})}), () => {
      task.status = value; render();
    }, () => ({kind: 'field', label, cycleId: state.cycle.id,
      taskId: task.id, field: 'status', before: task.status, after: value}));
  }
  function shift(taskId, delta) {
    const group = state.groups.find(item => item.task_ids.includes(taskId));
    const task = state.tasks.find(item => item.id === taskId);
    const peers = group.task_ids.filter(id => {
      const item = state.tasks.find(candidate => candidate.id === id);
      return item && statusRank(item) === statusRank(task);
    });
    const index = peers.indexOf(taskId), adjacent = peers[index + delta];
    if (!adjacent) return;
    state.groups = moveTask(state.groups, taskId, group.id, group.task_ids.indexOf(adjacent));
    layoutSave('Move task').then(() => document.querySelector(`[data-task-id="${CSS.escape(taskId)}"] .task-title`)?.focus());
  }
  function options(items, selected) {
    const select = element('select'); select.dataset.mutate = '';
    for (const [value, name] of items) {
      const option = element('option', '', name); option.value = value;
      option.selected = value === selected; select.append(option);
    }
    return select;
  }
  function updateInfoControls(detail) {
    if (infoTask?.id !== detail.task.id || !$('#task-info').open) return;
    const blocked = Boolean(detail.pending || busy || failure);
    $('#task-context-edit').disabled = blocked;
    $('#task-context-save').disabled = blocked || detail.context === (detail.task.body || '');
    $('#task-context-cancel').disabled = Boolean(detail.pending);
    $('#task-context-input').readOnly = Boolean(detail.pending);
    $('#task-comment-input').readOnly = Boolean(detail.pending);
    $('#task-comment-save').disabled = blocked || !detail.comment.trim();
  }
  function renderTaskInfo(detail) {
    if (infoTask?.id !== detail.task.id || !$('#task-info').open) return;
    $('#task-info-context').hidden = false;
    $('#task-info-comments').hidden = false;
    $('#task-info-body').textContent = detail.task.body || 'No context yet.';
    $('#task-context-edit').hidden = detail.editing;
    $('#task-context-form').hidden = !detail.editing;
    $('#task-context-input').value = detail.context;
    $('#task-comment-input').value = detail.comment;
    for (const kind of ['context', 'comment']) {
      const message = $('#task-' + kind + '-message');
      message.textContent = detail.pending === kind ? 'Saving…' : detail[kind + 'Message'] || '';
      message.setAttribute('role', detail[kind + 'Error'] ? 'alert' : 'status');
    }
    const list = $('#task-info-comment-list'); list.replaceChildren();
    for (const comment of detail.comments) {
      const item = element('div', 'task-info-comment');
      item.append(element('strong', '', comment.author || 'Comment'), element('p', '', comment.body || ''));
      list.append(item);
    }
    if (!detail.comments.length) list.append(element('p', 'muted', 'No comments yet.'));
    updateInfoControls(detail);
  }
  function saveInfo(kind, action) {
    const detail = taskDetails.get(infoTask?.id);
    if (!detail || detail.pending || busy || failure) return;
    detail.pending = kind; detail[kind + 'Error'] = false; detail[kind + 'Message'] = '';
    busy++; renderTaskInfo(detail); indicator();
    // Share the outline's write queue, but report failures beside their draft.
    chain = chain.then(async () => {
      try { await action(detail); }
      catch (error) {
        detail[kind + 'Error'] = true;
        detail[kind + 'Message'] = error.message + ' Your draft is kept.';
      } finally {
        detail.pending = null; busy--; renderTaskInfo(detail); indicator();
      }
    });
  }
  function saveContext() {
    const detail = taskDetails.get(infoTask?.id);
    if (!detail || detail.context === (detail.task.body || '')) return;
    const body = detail.context, before = detail.task.body || '', cycleId = state.cycle?.id;
    saveInfo('context', async current => {
      const url = '/api/tasks/' + encodeURIComponent(current.task.id);
      const latest = await request(url);
      if (!latest.task) throw new Error('This task is no longer available.');
      const saved = latest.task.body || '';
      if (saved !== body && saved !== before) {
        current.task = latest.task;
        actionHistory.clear();
        throw new Error('Context changed in Hermes. Review the saved context above before saving your draft.');
      }
      if (saved !== body) await request(url, {method: 'PATCH', body: JSON.stringify({body})});
      current.task.body = body; current.context = body; current.editing = false;
      current.contextMessage = 'Context saved.';
      const task = state.tasks.find(item => item.id === current.task.id);
      if (task) task.body = body;
      if (cycleId === state.cycle?.id) actionHistory.record({kind: 'field', label: 'Edit task context',
        cycleId, taskId: current.task.id, field: 'body', before, after: body});
    });
  }
  function saveComment() {
    const detail = taskDetails.get(infoTask?.id), text = detail?.comment.trim();
    if (!text) return;
    saveInfo('comment', async current => {
      const url = '/api/tasks/' + encodeURIComponent(current.task.id) + '/comments';
      let comment;
      if (current.commentAttempt?.text === text) {
        // Observe an uncertain previous POST before the user retries it.
        const data = await request(url);
        current.comments = data.comments || [];
        comment = current.comments.find(item => !current.commentAttempt.ids.includes(item.id) &&
          item.author === 'ricardo' && item.body === text);
      }
      if (!comment) {
        current.commentAttempt = {text, ids: current.comments.map(item => item.id)};
        const result = await request(url, {method: 'POST', body: JSON.stringify({text, author: 'ricardo'})});
        comment = result.comment;
        if (!comment?.id) throw new Error('Comment posting could not be confirmed. Check the comments before retrying.');
      }
      if (!current.comments.some(item => item.id === comment.id)) current.comments.push(comment);
      current.comment = ''; current.commentAttempt = null;
      current.commentMessage = 'Comment added.';
    });
  }
  function quickComment(task) {
    const draft = quickComments.get(task.id) || {text: '', pending: false, message: '', error: false};
    quickComments.set(task.id, draft);
    const form = element('form', 'quick-comment');
    const label = element('label', '', 'Quick comment');
    const input = element('textarea'); input.rows = 2; input.value = draft.text;
    input.placeholder = 'Add a note…'; input.setAttribute('aria-label', 'Quick comment: ' + task.title);
    label.append(input);
    const post = element('button', 'primary', 'Post comment'); post.type = 'submit';
    const message = element('p', 'quick-comment-message', draft.message);
    message.setAttribute('role', draft.error ? 'alert' : 'status');
    const sync = () => { input.readOnly = draft.pending; post.disabled = draft.pending || !draft.text.trim(); };
    input.oninput = () => { draft.text = input.value; draft.message = ''; message.textContent = ''; sync(); };
    input.onkeydown = event => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.isComposing) {
        event.preventDefault(); form.requestSubmit();
      }
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const text = draft.text.trim();
      if (!text || draft.pending) return;
      draft.pending = true; draft.message = 'Posting…'; draft.error = false;
      message.textContent = draft.message; sync();
      try {
        const result = await request('/api/tasks/' + encodeURIComponent(task.id) + '/comments',
          {method: 'POST', body: JSON.stringify({text, author: 'ricardo'})});
        const cached = taskDetails.get(task.id);
        if (result.comment?.id && cached?.comments && !cached.comments.some(item => item.id === result.comment.id)) {
          cached.comments.push(result.comment);
        }
        draft.text = ''; draft.message = 'Comment added.';
        if (input.isConnected) input.value = '';
      } catch (error) {
        draft.error = true; draft.message = 'Comment not posted: ' + error.message;
      } finally {
        draft.pending = false;
        if (message.isConnected) {
          message.textContent = draft.message; message.setAttribute('role', draft.error ? 'alert' : 'status'); sync();
        }
      }
    };
    sync();
    form.append(label, post, message);
    return form;
  }
  async function openTaskInfo(task) {
    const dialog = $('#task-info');
    const requestId = ++infoRequest;
    infoTask = task;
    $('#task-info-title').textContent = task.title;
    $('#task-info-meta').replaceChildren();
    $('#task-info-body').textContent = '';
    $('#task-info-context').hidden = true;
    $('#task-info-comments').hidden = true;
    $('#task-info-message').textContent = 'Loading task details…';
    $('#task-info-message').setAttribute('role', 'status');
    $('#task-info-retry').hidden = true;
    $('#task-info-full').href = '/?tab=board&entity=' + encodeURIComponent('task:' + task.id);
    const t3Url = root.HermesT3.taskThreadUrl(task.id);
    $('#task-info-t3').hidden = !t3Url;
    if (t3Url) $('#task-info-t3').href = t3Url;
    dialog.setAttribute('aria-busy', 'true');
    document.querySelectorAll('.task-actions[open]').forEach(menu => { menu.open = false; });
    if (!dialog.open) dialog.showModal();
    try {
      // Clicking outside a title blurs and saves it before the details read.
      await chain;
      const data = await request('/api/tasks/' + encodeURIComponent(task.id));
      if (requestId !== infoRequest || !dialog.open) return;
      if (!data.task) throw new Error('Task details are no longer available.');
      const saved = data.task;
      $('#task-info-title').textContent = saved.title;
      $('#task-info-message').textContent = '';
      const fields = [
        ['Status', statusNames[saved.status] || saved.status],
        ['Project', task.project_name || saved.project_id || 'Unassigned'],
        ['Assigned to', saved.assignee || 'Unassigned'],
        ['Due date', saved.due_date || 'No due date'],
      ];
      for (const [label, value] of fields) {
        const field = element('div');
        field.append(element('dt', '', label), element('dd', '', value));
        $('#task-info-meta').append(field);
      }
      let detail = taskDetails.get(task.id);
      if (!detail) {
        detail = {task: saved, context: saved.body || '', comment: '', editing: false};
        taskDetails.set(task.id, detail);
      } else {
        if (detail.context === (detail.task.body || '')) detail.context = saved.body || '';
        detail.task = saved;
      }
      detail.comments = Array.isArray(data.comments) ? data.comments : [];
      renderTaskInfo(detail); indicator();
    } catch (error) {
      if (requestId !== infoRequest || !dialog.open) return;
      $('#task-info-message').textContent = error.message;
      $('#task-info-message').setAttribute('role', 'alert');
      $('#task-info-retry').hidden = false;
    } finally {
      if (requestId === infoRequest) dialog.setAttribute('aria-busy', 'false');
    }
  }
  function row(task, group, completed = false) {
    const node = element('div', 'task-row' + (terminal(task) ? ' finished' : '') + (completed ? ' done-task-row' : ''));
    node.dataset.taskId = task.id;
    node.onclick = event => {
      if (Date.now() < ignoreRowClickUntil || event.defaultPrevented ||
          event.target.closest('textarea, input, button, a, summary, select, details, label') ||
          window.getSelection()?.toString()) return;
      openTaskInfo(task);
    };
    if (!completed) {
      const handle = button('⠿', 'Drag task: ' + task.title, () => {}, 'drag-handle icon-button');
      handle.tabIndex = -1; handle.setAttribute('aria-hidden', 'true'); node.append(handle);
      const label = element('label', 'check-wrap');
      const check = element('input', 'task-check'); check.type = 'checkbox'; check.checked = terminal(task);
      check.dataset.mutate = ''; check.dataset.taskStatus = '';
      check.setAttribute('aria-label', 'Complete task: ' + task.title);
      check.onchange = () => statusSave(task, check.checked ? 'done' : 'ready');
      label.append(check); node.append(label);
    }
    const content = element('div', 'task-content');
    const input = element('textarea', 'task-title'); input.rows = 1; input.maxLength = 2000;
    input.value = drafts.get(task.id) ?? task.title;
    input.setAttribute('aria-label', 'Task: ' + task.title);
    input.oninput = () => {
      nativeHistoryField = input;
      if (input.value === task.title) drafts.delete(task.id); else drafts.set(task.id, input.value);
      resize(input); indicator();
    };
    input.onblur = () => { nativeHistoryField = null; titleSave(task, input); };
    input.onkeydown = event => {
      if (event.key === 'Escape') { input.value = task.title; drafts.delete(task.id); resize(input); input.blur(); }
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); input.blur(); }
      if (!completed && event.altKey && ['ArrowUp', 'ArrowDown'].includes(event.key)) {
        event.preventDefault(); if (!busy && !failure) shift(task.id, event.key === 'ArrowUp' ? -1 : 1);
      }
    };
    content.append(input);
    const meta = element('div', 'task-meta');
    if (completed) meta.append(element('span', '', group.name));
    if (task.status !== 'ready' && task.status !== 'backlog') meta.append(element('span',
      task.status === 'blocked' ? 'blocked' : task.status === 'in_progress' ? 'in-progress' : '',
      statusNames[task.status] || task.status));
    if (task.project_name && task.project_name !== group.name) meta.append(element('span', '', task.project_name));
    if (task.due_date) meta.append(element('span', '', 'Due ' + task.due_date));
    if (task.assignee && !['ricardo', 'user'].includes(task.assignee)) meta.append(element('span', '', task.assignee));
    const t3Url = root.HermesT3.taskThreadUrl(task.id);
    if (t3Url) {
      const t3 = element('a', '', 'T3 thread');
      t3.href = t3Url;
      t3.setAttribute('aria-label', 'Open or create a T3 thread for ' + task.title);
      meta.append(t3);
    }
    const focusButton = button('', 'Current focus: ' + task.title,
      () => selectFocus(task.id, !state.current_focus?.tasks.some(entry => entry.task_id === task.id)), 'focus-toggle');
    delete focusButton.dataset.mutate;
    focusButton.dataset.focusTask = task.id;
    focusButton.setAttribute('role', 'switch');
    const focusIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    focusIcon.setAttribute('viewBox', '0 0 24 24');
    focusIcon.setAttribute('fill', 'none');
    focusIcon.setAttribute('stroke', 'currentColor');
    focusIcon.setAttribute('stroke-width', '1.7');
    focusIcon.setAttribute('aria-hidden', 'true');
    for (const radius of [9, 5, 1]) {
      const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', '12'); circle.setAttribute('cy', '12');
      circle.setAttribute('r', radius); focusIcon.append(circle);
    }
    const focusTrack = element('span', 'focus-switch-track');
    focusTrack.setAttribute('aria-hidden', 'true');
    focusTrack.append(element('span', 'focus-switch-thumb'));
    focusButton.append(focusIcon, element('span', 'focus-switch-label', 'Focus'), focusTrack);
    const timer = element('span', 'focus-time', '0:00:00');
    timer.setAttribute('role', 'timer'); timer.setAttribute('aria-live', 'off');
    timer.setAttribute('aria-label', 'Accumulated focus time');
    timer.title = 'Accumulated focus time';
    focusTimers.set(task.id, timer);
    const focusControls = element('div', 'focus-controls');
    focusControls.append(focusButton, timer);
    content.append(meta, focusControls); node.append(content);
    const details = element('details', 'task-actions');
    const summary = element('summary', '', '⋯'); summary.setAttribute('aria-label', 'Options: ' + task.title);
    details.append(summary);
    const menu = element('div', 'action-menu');
    if (!completed) {
      const topicLabel = element('label', '', 'Move to topic');
      const topicSelect = options(state.groups.map(item => [item.id, item.name]), group.id);
      topicSelect.setAttribute('aria-label', 'Move to topic');
      topicSelect.onchange = () => {
        state.groups = moveTask(state.groups, task.id, topicSelect.value, Infinity); layoutSave('Move task');
      };
      topicLabel.append(topicSelect); menu.append(topicLabel);
    }
    const statusLabel = element('label', '', 'Status');
    const statusSelect = options(Object.entries(statusNames), task.status);
    statusSelect.dataset.taskStatus = '';
    statusSelect.setAttribute('aria-label', 'Status');
    statusSelect.onchange = () => statusSave(task, statusSelect.value);
    statusLabel.append(statusSelect); menu.append(statusLabel, quickComment(task));
    if (!completed) {
      const up = button('↑ Move up', 'Move task up', () => shift(task.id, -1), '');
      const down = button('↓ Move down', 'Move task down', () => shift(task.id, 1), '');
      menu.append(up, down);
    }
    const more = element('button', '', 'More info'); more.type = 'button';
    more.onclick = () => openTaskInfo(task); menu.append(more);
    const full = element('a', '', 'Open full task ↗');
    full.href = '/?tab=board&entity=' + encodeURIComponent('task:' + task.id);
    menu.append(full); details.append(menu); node.append(details);
    if (completed) {
      const restore = button('Restore', 'Restore task: ' + task.title,
        () => statusSave(task, 'ready', 'Restore task'), 'restore-task');
      restore.dataset.taskStatus = ''; node.append(restore);
    }
    return node;
  }
  function setShowFinished(value) {
    showFinished = value;
    $('#toggle-completed').setAttribute('aria-pressed', String(value));
    $('#toggle-completed').textContent = value ? 'Hide finished' : 'Show finished';
    render();
  }
  function renderDone(tasks, phrase) {
    const completed = state.groups.flatMap(group => group.task_ids
      .map(id => tasks.get(id)).filter(task => task?.status === 'done').map(task => ({task, group})));
    const visible = completed.filter(({task, group}) =>
      [task.title, task.project_name, group.name].some(value => (value || '').toLocaleLowerCase().includes(phrase)));
    $('#done-count').textContent = String(completed.length);
    $('#toggle-done').textContent = showFinished ? 'Hide done tasks' : 'Show done tasks';
    $('#toggle-done').setAttribute('aria-expanded', String(showFinished));
    const list = $('#done-list'); list.replaceChildren(); list.hidden = !showFinished;
    if (showFinished) {
      for (const {task, group} of visible) list.append(row(task, group, true));
      if (!visible.length) list.append(element('p', 'group-empty', phrase
        ? 'No done tasks match your search.' : 'No done tasks yet.'));
    }
    return showFinished ? visible.length : 0;
  }
  function render() {
    if (!state) return;
    focusTimers.clear();
    sortables.forEach(sortable => sortable.destroy()); sortables = [];
    const outline = $('#outline'), index = $('#topic-index'); outline.replaceChildren(); index.replaceChildren();
    const tasks = new Map(state.tasks.map(task => [task.id, task]));
    const open = state.tasks.filter(task => !terminal(task)).length;
    $('#task-count').textContent = `${open} open · ${state.tasks.length - open} finished`;
    $('#done-tasks').hidden = !state.cycle;
    if (!state.cycle) {
      $('#sprint-name').textContent = 'No active sprint'; $('#cycle-dates').textContent = 'Your workspace';
      const empty = element('div', 'empty'); empty.append(element('h2', '', 'No active sprint'),
        element('p', '', 'Choose or start a sprint in Hermes to build your outline.'));
      const link = element('a', '', 'Open sprint planning →'); link.href = '/?tab=board'; empty.append(link); outline.append(empty);
      indicator(); renderFocus(); return;
    }
    $('#sprint-name').textContent = state.cycle.name;
    const date = stamp => new Intl.DateTimeFormat(undefined, {month: 'short', day: 'numeric'}).format(new Date(stamp * 1000));
    $('#cycle-dates').textContent = date(state.cycle.start_date) + ' – ' + date(state.cycle.end_date);
    const phrase = $('#search').value.toLocaleLowerCase().trim();
    let matches = 0;
    for (const group of state.groups) {
      const members = group.task_ids.map(id => tasks.get(id)).filter(Boolean);
      const visible = orderTasks(members).filter(task => task.status !== 'done' && (showFinished || !terminal(task)) &&
        [task.title, task.project_name, group.name].some(value => (value || '').toLocaleLowerCase().includes(phrase)));
      if (phrase && !visible.length) continue;
      const section = element('section', 'topic'); section.id = 'topic-' + group.id;
      const link = element('a'); link.href = '#' + section.id;
      link.append(element('span', '', group.name), element('span', '', String(members.filter(task => !terminal(task)).length))); index.append(link);
      const header = element('div', 'topic-header');
      const fold = button(collapsed.has(group.id) ? '›' : '⌄', 'Toggle topic: ' + group.name,
        () => { collapsed.has(group.id) ? collapsed.delete(group.id) : collapsed.add(group.id); render(); });
      delete fold.dataset.mutate; fold.setAttribute('aria-expanded', String(!collapsed.has(group.id))); header.append(fold);
      header.append(element('span', 'hash', '#'));
      const heading = element('h2'), title = element('input'); title.value = group.name; title.maxLength = 120;
      title.setAttribute('aria-label', 'Topic name: ' + group.name); title.dataset.mutate = '';
      const rename = () => {
        if (!title.value.trim()) { title.value = group.name; return; }
        nativeHistoryField = null;
        if (title.value.trim() !== group.name) { group.name = title.value.trim(); layoutSave('Rename topic'); }
      };
      title.oninput = () => { nativeHistoryField = title; };
      title.onblur = rename; title.onkeydown = event => {
        if (event.key === 'Enter') title.blur();
        if (event.key === 'Escape') { title.value = group.name; title.blur(); }
      };
      heading.append(title); header.append(heading, element('span', 'topic-count', String(visible.length)));
      const details = element('details'), summary = element('summary', '', '⋯');
      summary.setAttribute('aria-label', 'Topic options: ' + group.name); details.append(summary);
      const menu = element('div', 'action-menu');
      for (const [delta, text] of [[-1, '↑ Move topic up'], [1, '↓ Move topic down']]) {
        menu.append(button(text, text, () => {
          const from = state.groups.indexOf(group), to = from + delta;
          if (to < 0 || to >= state.groups.length) return;
          state.groups.splice(from, 1); state.groups.splice(to, 0, group); layoutSave('Move topic');
        }, ''));
      }
      if (!members.length) menu.append(button('Remove empty topic', 'Remove empty topic', () => {
        state.groups = state.groups.filter(item => item.id !== group.id); layoutSave('Remove empty topic');
      }, ''));
      details.append(menu); header.append(details); section.append(header);
      const list = element('div', 'topic-list'); list.dataset.topicId = group.id;
      list.hidden = collapsed.has(group.id);
      for (const task of visible) list.append(row(task, group));
      if (!visible.length) list.append(element('p', 'group-empty', members.length ? 'All tasks here are finished.' : 'Drop a task here, or add a line.'));
      section.append(list);
      if (!collapsed.has(group.id)) section.append(button('+ Add a task', 'Add task to ' + group.name, () => compose('task', group.id), 'add-line'));
      outline.append(section); matches += visible.length;
      if (root.Sortable) sortables.push(new root.Sortable(list, {group: 'sprint-outline',
        handle: '.drag-handle', draggable: '.task-row', animation: 0, ghostClass: 'sort-ghost', chosenClass: 'sort-chosen',
        forceFallback: true, fallbackOnBody: true, delay: 150, delayOnTouchOnly: true,
        onEnd: event => {
          ignoreRowClickUntil = Date.now() + 350;
          const taskId = event.item.dataset.taskId, targetId = event.to.dataset.topicId;
          const target = state.groups.find(item => item.id === targetId);
          const remaining = target.task_ids.filter(id => id !== taskId);
          // Anchor to peers in the displayed status bucket, even if the saved
          // arrangement interleaves statuses or includes hidden finished tasks.
          const rank = statusRank(tasks.get(taskId));
          const peers = [...event.to.querySelectorAll('.task-row')]
            .filter(node => statusRank(tasks.get(node.dataset.taskId)) === rank);
          const index = peers.indexOf(event.item);
          const nextId = peers[index + 1]?.dataset.taskId, priorId = peers[index - 1]?.dataset.taskId;
          const position = nextId ? remaining.indexOf(nextId)
            : priorId ? remaining.indexOf(priorId) + 1 : remaining.length;
          state.groups = moveTask(state.groups, taskId, targetId, position); layoutSave('Move task');
        }}));
    }
    if (!state.groups.length && !phrase) {
      const empty = element('div', 'empty'); empty.append(element('h2', '', 'This sprint has no tasks yet'),
        element('p', '', 'Add your first task or a work topic to get started.')); outline.append(empty);
    }
    matches += renderDone(tasks, phrase);
    const doneLink = element('a'); doneLink.href = '#done-tasks';
    doneLink.append(element('span', '', 'Done this sprint'), element('span', '', $('#done-count').textContent));
    doneLink.onclick = () => setShowFinished(true); index.append(doneLink);
    $('#no-results').hidden = !phrase || matches > 0;
    document.querySelectorAll('.task-title').forEach(resize); indicator(); renderFocus();
  }
  async function load({resetHistory = false} = {}) {
    const version = ++refreshVersion;
    $('#save-state').textContent = 'Loading…';
    try {
      const latest = await request('/api/sprint-editor');
      if (version !== refreshVersion) { indicator(); return; }
      if (resetHistory || viewKey(state) !== viewKey(latest)) actionHistory.clear();
      if (state?.cycle?.id !== latest.cycle?.id) focusSnapshot = null;
      state = latest; mergeFocusTiming(latest);
      savedGroups = clone(latest.groups); failure = null; localChange = false;
      render();
    } catch (error) {
      if (version !== refreshVersion) return;
      failure = {error, retry: load}; indicator();
      if (!state) $('#outline').replaceChildren(element('p', 'empty', 'Your sprint could not load. Use Retry save to reconnect.'));
    }
  }
  function compose(mode, groupId) {
    composeMode = mode; creationKey = 'sprint-editor-' + crypto.randomUUID();
    $('#compose-heading').textContent = mode === 'task' ? 'New task' : 'New work topic';
    $('#compose-label').textContent = mode === 'task' ? 'Task title' : 'Topic name';
    $('#compose-submit').textContent = mode === 'task' ? 'Add task' : 'Add topic';
    $('#compose-title').value = ''; $('#compose-title').maxLength = mode === 'task' ? 2000 : 120;
    $('#compose-title').readOnly = false; $('#compose-topic').disabled = false;
    $('#compose-error').textContent = '';
    const select = $('#compose-topic'); select.replaceChildren();
    for (const group of state.groups) {
      const option = element('option', '', group.name); option.value = group.id; select.append(option);
    }
    if (groupId) select.value = groupId;
    select.hidden = mode !== 'task' || !state.groups.length;
    $('#compose-topic-label').hidden = select.hidden;
    $('#compose').showModal(); $('#compose-title').focus();
  }
  $('#compose-form').onsubmit = async event => {
    event.preventDefault();
    const title = $('#compose-title').value.trim(); if (!title) return;
    if (composeMode === 'topic') {
      state.groups.push({id: 'topic:' + crypto.randomUUID(), name: title, task_ids: []});
      $('#compose').close(); layoutSave('Add topic'); return;
    }
    creating = true;
    $('#compose-submit').disabled = true; $('#compose-cancel').disabled = true;
    $('#compose-title').readOnly = true; $('#compose-topic').disabled = true;
    $('#compose-error').textContent = '';
    try {
      const groupId = $('#compose-topic').value;
      const result = await request('/api/tasks', {method: 'POST', body: JSON.stringify({
        title, sprint_id: state.cycle.id, idempotency_key: creationKey})});
      if (!result.task_id || result.sprint_assigned === false) throw new Error('Task creation needs attention. Open the Board before retrying.');
      const latest = await request('/api/sprint-editor');
      if (latest.cycle?.id !== state.cycle.id) throw new Error('The sprint changed. Your task was created; reload saved to find it.');
      // Compose may stay open while another client arranges the sprint.
      // Start from that client's saved layout before placing the new task.
      const priorIds = new Set(state.groups.map(group => group.id));
      const beforeGroups = latest.groups.map(group => ({...group,
        task_ids: group.task_ids.filter(id => id !== result.task_id)}))
        .filter(group => group.task_ids.length || priorIds.has(group.id));
      state = latest; savedGroups = clone(latest.groups);
      state.groups = reconcile(latest.groups, state.tasks);
      if (state.groups.some(group => group.id === groupId)) state.groups = moveTask(state.groups, result.task_id, groupId, Infinity);
      const created = latest.tasks.find(task => task.id === result.task_id);
      const entry = {kind: 'creation', label: 'Add task', cycleId: state.cycle.id,
        taskId: result.task_id, before: null, after: state.cycle.id,
        beforeGroups, afterGroups: clone(state.groups), guard: creationGuard(created)};
      $('#compose').close(); layoutSave('Add task', entry);
    } catch (error) {
      $('#compose-error').textContent = error.message;
      $('#compose-submit').textContent = 'Retry this task';
    }
    finally {
      creating = false; $('#compose-submit').disabled = false; $('#compose-cancel').disabled = false;
    }
  };
  $('#compose').oncancel = event => { if (creating) event.preventDefault(); };
  $('#task-info-close').onclick = () => $('#task-info').close();
  $('#task-info').onclose = () => { infoRequest++; };
  $('#task-info-retry').onclick = () => { if (infoTask) openTaskInfo(infoTask); };
  $('#task-context-edit').onclick = () => {
    const detail = taskDetails.get(infoTask?.id); if (!detail) return;
    detail.editing = true; renderTaskInfo(detail); $('#task-context-input').focus();
  };
  $('#task-context-cancel').onclick = () => {
    const detail = taskDetails.get(infoTask?.id); if (!detail || detail.pending) return;
    detail.context = detail.task.body || ''; detail.editing = false;
    detail.contextMessage = ''; detail.contextError = false;
    renderTaskInfo(detail); indicator(); $('#task-context-edit').focus();
  };
  for (const kind of ['context', 'comment']) {
    const input = $('#task-' + kind + '-input');
    input.oninput = () => {
      const detail = taskDetails.get(infoTask?.id); if (!detail) return;
      detail[kind] = input.value; updateInfoControls(detail); indicator();
    };
    const save = kind === 'context' ? saveContext : saveComment;
    $('#task-' + kind + '-form').onsubmit = event => { event.preventDefault(); save(); };
    input.onkeydown = event => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.isComposing) {
        event.preventDefault(); save();
      }
    };
  }
  $('#compose-cancel').onclick = () => $('#compose').close();
  $('#add-task').onclick = () => compose('task'); $('#add-topic').onclick = () => compose('topic');
  $('#search').oninput = render;
  $('#clear-search').onclick = () => { $('#search').value = ''; render(); $('#search').focus(); };
  $('#toggle-completed').onclick = () => setShowFinished(!showFinished);
  $('#toggle-done').onclick = () => setShowFinished(!showFinished);
  $('#retry').onclick = async () => {
    const prior = failure; if (!prior) return;
    failure = null;
    if (prior.error.status === 409 && !prior.historyDirection) {
      try {
        const latest = await request('/api/sprint-editor');
        if (latest.cycle?.id !== state.cycle?.id) { failure = prior; indicator(); return; }
        state.revision = latest.revision; state.tasks = latest.tasks;
        state.groups = reconcile(state.groups, latest.tasks); layoutSave();
      } catch (error) { failure = {...prior, error}; indicator(); }
    } else prior.retry();
  };
  $('#discard').onclick = () => { drafts.clear(); load({resetHistory: true}); };
  $('#clear-focus').onclick = () => selectFocus(null);
  $('#refresh').onclick = () => {
    if (busy || failure || drafts.size || infoDirty()) { $('#save-state').textContent = 'Save your draft before refreshing'; return; }
    load({resetHistory: true});
  };
  $('#undo')?.addEventListener('click', () => undoRedo('undo'));
  $('#redo')?.addEventListener('click', () => undoRedo('redo'));
  document.addEventListener('keydown', event => {
    const direction = historyShortcut(event), active = document.activeElement;
    if (direction) {
      const textInput = active?.matches('textarea, input:not([type=checkbox]):not([type=button]), [contenteditable=true]');
      if ($('#compose').open || $('#task-info').open || active?.isContentEditable || active?.id === 'search' ||
          active?.closest?.('.quick-comment') ||
          (textInput && (nativeHistoryField === active || drafts.size))) return;
      event.preventDefault(); undoRedo(direction); return;
    }
    if (event.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) && !$('#compose').open && !$('#task-info').open) {
      event.preventDefault(); $('#search').focus();
    }
  });
  document.addEventListener('click', event => {
    document.querySelectorAll('.task-actions[open], .topic-header details[open]').forEach(details => {
      if (!details.contains(event.target)) details.open = false;
    });
  });
  window.addEventListener('beforeunload', event => {
    const quickDraft = [...quickComments.values()].some(draft => draft.pending || draft.text.trim());
    if (busy || failure || drafts.size || infoDirty() || localChange || quickDraft) { event.preventDefault(); event.returnValue = ''; }
  });
  let resizeFrame;
  window.addEventListener('resize', () => {
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(() => document.querySelectorAll('.task-title').forEach(resize));
  });
  document.addEventListener('visibilitychange', () => {
    renderFocusTimers();
    if (!document.hidden && !focusSaving) void refreshFocusTiming();
  });
  setInterval(() => {
    if (!document.hidden && !focusSaving) void refreshFocusTiming();
  }, 15000);
  // Refresh external Hermes edits only while no field, menu or draft is active.
  setInterval(() => {
    if (!document.hidden && !focusSaving && !busy && !failure && !drafts.size && !infoDirty() && !$('#compose').open && !$('#task-info').open &&
        !document.querySelector('details[open]') && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) load();
  }, 60000);
  load();
})(typeof window === 'undefined' ? globalThis : window);
