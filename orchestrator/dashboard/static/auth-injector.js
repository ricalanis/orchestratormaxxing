/** Dashboard browser auth: same-origin cookies and explicit CSRF for writes. */
(function () {
    const MUTATING = new Set(['POST', 'PATCH', 'DELETE', 'PUT']);
    const originalFetch = window.fetch;

    function requestMethod(input, init) {
        return ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    }

    function requestHeaders(input, init) {
        if (init && init.headers !== undefined) return new Headers(init.headers);
        if (input && input.headers !== undefined) return new Headers(input.headers);
        return new Headers();
    }

    function isSameOrigin(input) {
        try {
            const raw = typeof input === 'string' || input instanceof URL
                ? input : input.url;
            return new URL(raw, window.location.href).origin === window.location.origin;
        } catch (e) { return false; }
    }

    function showLoginNotice() {
        if (document.getElementById('hermes-login-notice')) return;
        const notice = document.createElement('aside');
        notice.id = 'hermes-login-notice';
        notice.setAttribute('role', 'status');
        // Reuse the dashboard palette; keep the notice outside the document flow.
        notice.style.cssText = 'position:fixed;bottom:16px;right:16px;max-width:calc(100% - 32px);'
            + 'padding:12px 16px;background:var(--color-panel, #111114);'
            + 'color:var(--color-ink, #e4e4e7);border:1px solid var(--color-rule, #303037);'
            + 'border-radius:5px;z-index:10000;font:inherit';
        notice.appendChild(document.createTextNode('Sign in to save changes. '));
        const link = document.createElement('a');
        link.href = '/login';
        link.textContent = 'Sign in';
        link.style.cssText = 'color:inherit;text-decoration:underline;display:inline-flex;'
            + 'align-items:center;min-height:44px;white-space:nowrap';
        notice.appendChild(link);
        document.body.appendChild(notice);
    }

    window.fetch = async function (input, init) {
        const mutating = MUTATING.has(requestMethod(input, init));
        const sameOrigin = isSameOrigin(input);
        let next = init;
        if (sameOrigin) {
            next = { ...(init || {}), credentials: 'same-origin' };
            if (mutating) {
                const headers = requestHeaders(input, init);
                headers.set('X-Hermes-CSRF', '1');
                next.headers = headers;
            }
        }
        const response = await originalFetch.call(this, input, next);
        if (response.status === 401 && mutating && sameOrigin) showLoginNotice();
        return response;
    };
})();
