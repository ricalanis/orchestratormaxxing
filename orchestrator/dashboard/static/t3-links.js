(function (root) {
  'use strict';
  function taskThreadUrl(taskId) {
    if (typeof taskId !== 'string' || !/^[A-Za-z0-9:_-]{1,200}$/.test(taskId)) return null;
    const url = new URL('t3code://new');
    url.searchParams.set('hermesTask', taskId);
    return url.href;
  }
  const api = {taskThreadUrl};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.HermesT3 = api;
})(typeof window !== 'undefined' ? window : globalThis);
