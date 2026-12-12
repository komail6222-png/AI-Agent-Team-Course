(() => {
    // Signed-in workspace only: show the account and sign out; send expired sessions to the sign-in page.
    const nativeFetch = window.fetch.bind(window);
    let accounts = false;
    window.fetch = async (...args) => {
        const response = await nativeFetch(...args);
        const target = String(args[0] && args[0].url ? args[0].url : args[0]);
        if (accounts && response.status === 401 && (target.startsWith('/api/') || target.startsWith(location.origin + '/api/'))) {
            location.replace('/login');
        }
        return response;
    };
    const label = (en, ar) => {
        let language = 'en';
        try { language = localStorage.getItem('agent-team-language') === 'ar' ? 'ar' : 'en'; } catch {}
        return language === 'ar' ? ar : en;
    };
    async function start() {
        let me;
        try { me = await (await nativeFetch('/api/auth/me', {credentials: 'same-origin'})).json(); } catch { return; }
        if (!me || !me.accounts) return;
        accounts = true;
        if (!me.username) { location.replace('/login'); return; }
        const holder = document.querySelector('.environment');
        if (!holder || document.getElementById('account-menu')) return;
        const box = document.createElement('span');
        box.id = 'account-menu';
        box.className = 'account-menu';
        const name = document.createElement('span');
        name.className = 'badge subtle account-name';
        name.textContent = '👤 ' + me.username;
        name.title = label('Signed in as ', 'مسجّل الدخول باسم ') + me.username;
        const out = document.createElement('button');
        out.type = 'button';
        out.id = 'sign-out';
        out.className = 'secondary compact';
        const paint = () => { out.textContent = label('Sign out', 'تسجيل الخروج'); };
        paint();
        document.addEventListener('click', event => { if (event.target && event.target.id === 'language-toggle') setTimeout(paint, 0); });
        out.addEventListener('click', async () => {
            out.disabled = true;
            try { await nativeFetch('/api/auth/logout', {method: 'POST', credentials: 'same-origin'}); } finally { location.replace('/login'); }
        });
        box.append(name, out);
        holder.append(box);
        const foot = document.querySelector('.sidebar-foot .mini-tag');
        if (foot) foot.textContent = label('PRIVATE', 'خاص');
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
