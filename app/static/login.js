(() => {
    const AR = {
        'SOFTWARE WORKSPACE': 'مساحة تطوير البرمجيات',
        'Your next idea. A working prototype.': 'فكرتك القادمة. نموذج أولي يعمل.',
        'Three agents plan, build and test small web applications. You approve every plan before any code is written.':
            'ثلاثة وكلاء يخططون ويبنون ويختبرون تطبيقات ويب صغيرة. أنت تعتمد كل خطة قبل كتابة أي كود.',
        'Your projects are private to your account': 'مشاريعك خاصة بحسابك فقط',
        'Generated code runs only in an isolated sandbox': 'الكود المُولَّد يعمل فقط داخل بيئة معزولة',
        'Each account has a fair AI usage allowance': 'لكل حساب رصيد عادل من استخدام الذكاء الاصطناعي',
        'Sign in': 'تسجيل الدخول', 'Create account': 'إنشاء حساب', 'Welcome back': 'مرحباً بعودتك',
        'Create your account': 'أنشئ حسابك', 'Username': 'اسم المستخدم', 'Password': 'كلمة المرور',
        'Show': 'إظهار', 'Hide': 'إخفاء',
        'At least 10 characters, not containing your username.': '10 أحرف على الأقل، ولا تحتوي على اسم المستخدم.',
        'Invitation code': 'رمز الدعوة', 'Ask your team leader for the class invitation code.': 'اطلب رمز الدعوة من قائد الفريق.',
        'New accounts are created by the team administrator.': 'ينشئ مسؤول الفريق الحسابات الجديدة.',
        'Please wait…': 'يرجى الانتظار…',
        'Enter a username of 3–32 letters, numbers, dots, dashes or underscores.': 'أدخل اسم مستخدم من 3 إلى 32 حرفاً أو رقماً أو نقطة أو شرطة.',
        'Enter a password of at least 10 characters.': 'أدخل كلمة مرور من 10 أحرف على الأقل.',
        'Enter the invitation code.': 'أدخل رمز الدعوة.',
        'Cannot reach the server. Check your connection and try again.': 'تعذّر الوصول إلى الخادم. تحقق من الاتصال وحاول مجدداً.',
        'Incorrect username or password.': 'اسم المستخدم أو كلمة المرور غير صحيحة.',
        'Too many failed sign-in attempts. Wait 15 minutes and try again.': 'محاولات فاشلة كثيرة. انتظر 15 دقيقة ثم حاول مجدداً.',
        'That username is already taken.': 'اسم المستخدم مستخدم مسبقاً.',
        'The invitation code is not correct.': 'رمز الدعوة غير صحيح.',
        'Choose a less predictable password that does not contain your username.': 'اختر كلمة مرور أقوى لا تحتوي على اسم المستخدم.',
        'Too many accounts were created from this connection. Try again later.': 'أُنشئت حسابات كثيرة من هذا الاتصال. حاول لاحقاً.'
    };
    let language = 'en';
    try { language = localStorage.getItem('agent-team-language') === 'ar' ? 'ar' : 'en'; } catch {}
    const t = text => language === 'ar' ? (AR[text] || text) : text;
    const $ = id => document.getElementById(id);
    let mode = 'signin', config = {registration: 'closed'};

    function paint() {
        document.documentElement.lang = language;
        document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr';
        document.querySelectorAll('[data-i18n]').forEach(node => { node.textContent = t(node.dataset.i18n); });
        $('login-language').textContent = language === 'ar' ? 'English' : 'العربية';
        $('show-password').textContent = t($('password').type === 'password' ? 'Show' : 'Hide');
        const register = mode === 'register';
        $('form-title').textContent = t(register ? 'Create your account' : 'Welcome back');
        $('auth-submit').textContent = t(register ? 'Create account' : 'Sign in');
        $('tab-signin').setAttribute('aria-selected', String(!register));
        $('tab-register').setAttribute('aria-selected', String(register));
        $('password').autocomplete = register ? 'new-password' : 'current-password';
        $('password-hint').hidden = !register;
        $('invite-row').hidden = !(register && config.registration === 'invite');
        $('tab-register').hidden = config.registration === 'closed';
        $('closed-note').hidden = config.registration !== 'closed';
    }
    function fail(message) { $('auth-error').textContent = t(message); $('auth-error').hidden = !message; }
    function setMode(next) { mode = next; fail(''); paint(); $('username').focus(); }

    $('tab-signin').addEventListener('click', () => setMode('signin'));
    $('tab-register').addEventListener('click', () => setMode('register'));
    $('login-language').addEventListener('click', () => {
        language = language === 'ar' ? 'en' : 'ar';
        try { localStorage.setItem('agent-team-language', language); } catch {}
        paint();
    });
    $('show-password').addEventListener('click', () => {
        const visible = $('password').type === 'password';
        $('password').type = visible ? 'text' : 'password';
        $('show-password').setAttribute('aria-pressed', String(visible));
        paint();
    });
    $('auth-form').addEventListener('submit', async event => {
        event.preventDefault();
        const username = $('username').value.trim(), password = $('password').value, invite = $('invite').value.trim();
        if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$/.test(username)) { fail('Enter a username of 3–32 letters, numbers, dots, dashes or underscores.'); $('username').focus(); return; }
        if (password.length < 10) { fail('Enter a password of at least 10 characters.'); $('password').focus(); return; }
        if (mode === 'register' && config.registration === 'invite' && !invite) { fail('Enter the invitation code.'); $('invite').focus(); return; }
        const button = $('auth-submit');
        button.disabled = true; button.textContent = t('Please wait…'); fail('');
        try {
            const response = await fetch(mode === 'register' ? '/api/auth/register' : '/api/auth/login', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, credentials: 'same-origin',
                body: JSON.stringify({username, password, invite_code: invite})
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                fail(typeof data.detail === 'string' ? data.detail : 'Incorrect username or password.');
                $('password').select();
                return;
            }
            location.replace('/');
        } catch {
            fail('Cannot reach the server. Check your connection and try again.');
        } finally {
            button.disabled = false; paint();
        }
    });
    fetch('/api/auth/config').then(r => r.json()).then(value => { config = value; paint(); }).catch(() => paint());
    paint();
    $('username').focus();
})();
