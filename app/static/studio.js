/* Friendly workspace tools. No model requests, approval changes or preview-origin access. */
(() => {
    'use strict';
    const get = id => document.getElementById(id);
    const make = (tag, text, className) => {
        const element = document.createElement(tag);
        if (text !== undefined) element.textContent = text;
        if (className) element.className = className;
        return element;
    };
    const idea = get('idea'), form = get('idea-form');
    const storageKey = 'agent-team-brief-v1';
    let provider = null;
    const intro = make('div', undefined, 'studio-intro');
    const heading = document.querySelector('.page-heading');
    heading.before(intro); intro.append(heading, document.querySelector('.agent-strip'));
    const sampleDescriptions = [
        ['web-sample', 'StudyBoard', 'Study tasks', 'One collection · search & CSV', '01'],
        ['store-sample', 'GameVault', 'Game store', 'Products · cart & demo orders', '02'],
        [null, 'StudioBook', 'Appointment booking', 'Services · agenda & bookings', '03'],
        [null, 'LaunchDesk', 'Project workspace', 'Projects · task status board', '04'],
        [null, 'ShineFlow', 'Car wash', 'Wash bays · booking & car status', '05']
    ];
    const samples = document.querySelector('.sample-card');
    samples.querySelector('strong').textContent = 'Examples, not project limits';
    samples.querySelector('p').textContent = 'Use your own idea. These examples only demonstrate different workflows.';
    [...samples.querySelectorAll('button')].forEach((button, index) => {
        const [id, name, label, description, number] = sampleDescriptions[index];
        if (id) button.id = id;
        if (name === 'ShineFlow') button.id = 'car-wash-sample';
        button.setAttribute('aria-label', button.textContent);
        button.classList.add('idea-example');
        button.dataset.exampleName = name;
        // Preserve accessible action names while presenting the shorter card labels.
        button.replaceChildren(make('span', number, 'example-number'), make('strong', label), make('small', description));
    });
    const examples=make('details',undefined,'idea-examples');examples.id='idea-examples';
    examples.append(make('summary','Explore optional examples'));samples.before(examples);examples.append(samples);
    form.append(examples);

    const composer = make('details', undefined, 'brief-composer');
    composer.id = 'brief-composer';
    composer.append(make('summary', 'Need help describing it? Build a clear brief'));
    const composerBody = make('div', undefined, 'composer-body');
    composerBody.append(make('p', 'Four small answers give Planning a useful starting point.', 'muted small'));
    const fields = [
        ['brief-name', 'App name', 'e.g. your project name', false, 80],
        ['brief-users', 'Who will use it?', 'e.g. a community sharing useful resources', false, 180],
        ['brief-pages', 'Main outcome', 'What should someone be able to accomplish?', true, 700],
        ['brief-rules', 'Actions and important rules', 'What can people do? What must be prevented?', true, 1200]
    ];
    fields.forEach(([id, title, placeholder, multiline, maximum]) => {
        const label = make('label', title);
        label.htmlFor = id;
        const input = make(multiline ? 'textarea' : 'input');
        input.id = id; input.placeholder = placeholder; input.maxLength = maximum;
        if (multiline) input.rows = 3;
        label.append(input); composerBody.append(label);
    });
    const composeError = make('p', '', 'composer-error');
    composeError.id = 'brief-compose-error'; composeError.setAttribute('role', 'alert'); composeError.hidden = true;
    const compose = make('button', 'Use this brief', 'secondary');
    compose.id = 'compose-brief'; compose.type = 'button';
    composerBody.append(composeError, compose, make('p', 'This helper arranges your words. Planning reviews the requirements after you create the project.', 'muted small'));
    composer.append(composerBody);
    idea.parentElement.insertBefore(composer, idea.previousElementSibling);

    const draftBar = make('div', undefined, 'draft-bar');
    const draftStatus = make('span', 'Your draft stays on this browser.', 'muted small');
    draftStatus.id = 'draft-status';
    const clearDraft = make('button', 'Clear draft', 'text-button');
    clearDraft.id = 'clear-brief'; clearDraft.type = 'button';
    draftBar.append(draftStatus, clearDraft);
    document.querySelector('.input-meta').after(draftBar);
    const readiness = make('div', undefined, 'brief-readiness');
    readiness.id = 'brief-readiness';
    readiness.append(make('span', 'Before you send', 'eyebrow accent'));
    const tips = make('div', undefined, 'brief-tips');
    ['Who uses it?', 'Which pages and data?', 'What rules must hold?'].forEach(text => tips.append(make('span', text)));
    readiness.append(tips);
    const readinessStatus = make('p', '', 'muted small');
    readinessStatus.id = 'brief-ready'; readinessStatus.setAttribute('role', 'status');
    readiness.append(readinessStatus); draftBar.after(readiness);
    const shortcut = make('p', 'Tip: Ctrl / ⌘ + Enter sends your brief when you are ready.', 'form-note shortcut-note');
    get('create-button').parentElement.after(shortcut);

    function refreshHints() {
        const length = idea.value.trim().length;
        readinessStatus.textContent = length < 10 ? 'Add at least 10 characters to start. Specific pages and rules help.' : 'Ready to send. Planning will clarify assumptions before you approve the design.';
        samples.querySelectorAll('button').forEach(button => {
            const selected = idea.value.startsWith('Build ' + button.dataset.exampleName);
            button.classList.toggle('selected', selected);
            button.setAttribute('aria-pressed', String(selected));
        });
    }
    function saveDraft() {
        refreshHints();
        try {
            if (!idea.value.trim()) { localStorage.removeItem(storageKey); draftStatus.textContent = 'Your draft stays on this browser.'; return; }
            localStorage.setItem(storageKey, JSON.stringify({idea: idea.value, kind: get('kind').value, profile: get('web-profile').value}));
            draftStatus.textContent = 'Draft saved on this browser · clear it anytime';
        } catch { draftStatus.textContent = 'Browser storage is unavailable. Keep your brief before refreshing.'; }
    }
    function changed() { delete form.dataset.requestKey; idea.dispatchEvent(new Event('input', {bubbles: true})); }
    compose.onclick = () => {
        const values = fields.map(([id]) => get(id).value.trim());
        composeError.hidden = values.every(Boolean);
        if (!composeError.hidden) { composeError.textContent = 'Add a name, audience, main outcome and important rules.'; get(fields[values.findIndex(value => !value)][0]).focus(); return; }
        const [name, users, goal, rules] = values;
        idea.value = `Build ${name}, a web prototype for ${users}.\nMain outcome: ${goal}.\nRequired actions and rules: ${rules}.\nPlanning should propose suitable pages, data and a user journey for this particular idea. Use a responsive, friendly interface with clear forms and empty/error states. Include actual acceptance tests and final guides after passing checks. Identify unsupported requirements before approval.`;
        get('kind').value = 'web';
        get('web-profile').value = provider === 'mock' ? 'collection' : 'application';
        composer.open = false; changed(); idea.focus();
    };
    clearDraft.onclick = () => {
        idea.value = ''; fields.forEach(([id]) => { get(id).value = ''; });
        changed(); idea.focus();
    };
    idea.addEventListener('input', saveDraft);
    get('kind').addEventListener('change', saveDraft);
    get('web-profile').addEventListener('change', saveDraft);
    document.addEventListener('studio-reset', saveDraft);
    document.addEventListener('studio-created', () => {
        try { localStorage.removeItem(storageKey); } catch { /* Storage is optional. */ }
        draftStatus.textContent = 'Brief sent to Planning.';
    });
    function ready(meta) {
        provider = meta.provider;
        try {
            const draft = JSON.parse(localStorage.getItem(storageKey));
            if (draft && typeof draft.idea === 'string' && draft.idea.length <= 4000 && ['web', 'cli'].includes(draft.kind) && ['application', 'collection', 'storefront', 'custom'].includes(draft.profile)) {
                idea.value = draft.idea; get('kind').value = draft.kind;
                get('web-profile').value = provider === 'mock' ? 'collection' : draft.profile;
                changed(); draftStatus.textContent = 'Your saved draft is ready to continue.';
            }
        } catch { /* Ignore unavailable or invalid local draft data. */ }
        refreshHints();
    }
    document.addEventListener('studio-ready', event => ready(event.detail));
    if (typeof runtimeMeta !== 'undefined' && runtimeMeta) ready(runtimeMeta);
    form.addEventListener('keydown', event => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && event.target === idea && !get('create-button').disabled) {
            event.preventDefault(); form.requestSubmit(get('create-button'));
        }
    });
    refreshHints();

    const devices = make('div', undefined, 'preview-devices');
    devices.setAttribute('role', 'group'); devices.setAttribute('aria-label', 'Preview viewport');
    devices.append(make('span', 'Try a screen size', 'muted small'));
    const frame = get('preview-frame');
    [['desktop', 'Desktop', '100%'], ['mobile', 'Mobile', '390px']].forEach(([name, title, width]) => {
        const button = make('button', title, 'secondary compact');
        button.type = 'button'; button.id = 'preview-' + name;
        button.setAttribute('aria-pressed', String(name === 'desktop'));
        button.onclick = () => {
            frame.style.width = width; frame.dataset.device = name;
            devices.querySelectorAll('button').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
            get('viewport-copy').textContent = name === 'mobile' ? 'Mobile · up to 390px wide. The same preview session stays open.' : 'Desktop · fills the workspace. The same preview session stays open.';
        };
        devices.append(button);
    });
    const viewportCopy = make('span', 'Desktop · fills the workspace.', 'muted small'); viewportCopy.id = 'viewport-copy';
    devices.append(viewportCopy); get('preview-status').after(devices);
    const observeFrame = new MutationObserver(() => { devices.hidden = frame.hidden; });
    observeFrame.observe(frame, {attributes: true, attributeFilter: ['hidden']}); devices.hidden = frame.hidden;
})();
