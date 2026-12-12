const $ = id => document.getElementById(id);
let current = null,
    snapshot = null,
    lastRevision = '',
    busy = false,
    selectedFile = null,
    selectedRun = null;
const drafts = new Map();
const approvalDrafts = new Map();
const clarificationDrafts = new Map();
let runtimeProvider = null;
let visibleProjects = 25, projectListRequest = 0;
let previewSession = null, previewRequest = 0;
let previewExpiresAt = 0, previewReady = false, toastTimer;
let runtimeMeta = null;
let previewRequestLimit = 40;
const fullWebsite=document.createElement('a');
fullWebsite.id='preview-new-tab';fullWebsite.className='secondary';fullWebsite.textContent='Open full website ↗';
fullWebsite.target='_blank';fullWebsite.rel='noopener noreferrer';fullWebsite.hidden=true;
$('start-preview').parentElement.append(fullWebsite);
const profileLabel = document.createElement('label');
profileLabel.id = 'web-profile-label';
profileLabel.textContent = 'Web experience';
const profile = document.createElement('select');
profile.id = 'web-profile';
profile.setAttribute('aria-label','Web experience');
for(const [value,text] of [['custom','AI-authored web application · beta'],['application','General web application'],['collection','Simple data application'],['storefront','Interactive online store']]) {
    const option=document.createElement('option');option.value=value;option.textContent=text;profile.append(option);
}
profile.value='application';
profileLabel.append(profile);
$('kind').parentElement.append(profileLabel);
const planningLabel=document.createElement('label');planningLabel.textContent='Planning approach';planningLabel.hidden=true;
const planningMode=document.createElement('select');planningMode.id='custom-planning';planningMode.setAttribute('aria-label','Planning approach');
for(const [value,text] of [['combined','Single proposal · existing'],['staged','Requirements, then API · experimental'],['constrained','Requirements, routes, then examples · experimental']]){const option=document.createElement('option');option.value=value;option.textContent=text;planningMode.append(option);}
const planningNote=document.createElement('p');planningNote.className='form-note';planningNote.textContent='Focused Planning uses one additional model call to design the API after the requirements. Both outputs still need your approval.';
planningLabel.append(planningMode,planningNote);profileLabel.after(planningLabel);
planningMode.onchange=()=>{delete $('idea-form').dataset.requestKey;ideaHelp();};
$('kind').value='web';
profileLabel.hidden = false;
const storeSample=document.createElement('button');
storeSample.id='store-sample';storeSample.type='button';storeSample.className='secondary';storeSample.textContent='Try interactive GameVault';
$('web-sample').parentElement.append(storeSample);
storeSample.onclick=async()=>{
    try{
        const sample=(await api('/api/samples')).find(s=>s.web_profile==='storefront');
        if(!sample)throw Error('Restart the workspace to load the interactive store sample.');
        $('idea').value=sample.idea;$('kind').value='web';profile.value='storefront';ideaHelp();
        $('idea').dispatchEvent(new Event('input',{bubbles:true}));
        delete $('idea-form').dataset.requestKey;$('idea').setSelectionRange(0,0);$('idea').scrollTop=0;$('idea').focus({preventScroll:true});error('');toast('Interactive store selected. Review your brief, then create the project.');
    }catch(e){error(e.message);}
};
for(const [name,label] of [['StudioBook appointments','Try appointment booking'],['LaunchDesk project board','Try project Kanban'],['ShineFlow car wash','Try car wash']]){
    const btn=document.createElement('button');btn.type='button';btn.className='secondary';btn.textContent=label;
    btn.dataset.aiSample='true';$('web-sample').parentElement.append(btn);
    btn.onclick=async()=>{try{const sample=(await api('/api/samples')).find(s=>s.name===name);if(!sample)throw Error('Restart the workspace to load new application samples.');
        $('idea').value=sample.idea;$('kind').value='web';profile.value='application';ideaHelp();delete $('idea-form').dataset.requestKey;$('idea').dispatchEvent(new Event('input',{bubbles:true}));$('idea').setSelectionRange(0,0);$('idea').scrollTop=0;$('idea').focus({preventScroll:true});error('');toast('General application selected. Review your brief, then create the project.');
    }catch(e){error(e.message);}};
}
profile.addEventListener('change',()=>{delete $('idea-form').dataset.requestKey;ideaHelp();});

function toast(message) {
    clearTimeout(toastTimer);
    $('toast').textContent = message;
    $('toast').hidden = false;
    toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500);
}
function library(open) {
    open = open && innerWidth <= 900;
    document.body.classList.toggle('library-open', open);
    $('sidebar-overlay').hidden = !open;
    $('toggle-sidebar').setAttribute('aria-expanded', String(open));
    $('project-library').inert = innerWidth <= 900 && !open;
    document.querySelector('main').inert = open;
    if (open) $('project-search').focus();
}
function activateTab(name, focus = false) {
    document.querySelectorAll('.tab').forEach(t => {
        const selected = t.dataset.tab === name;
        t.classList.toggle('active', selected);
        t.setAttribute('aria-selected', String(selected));
        t.tabIndex = selected ? 0 : -1;
        $('panel-' + t.dataset.tab).hidden = !selected;
        if (selected && focus) t.focus();
    });
}
function ideaHelp() {
    profileLabel.hidden = $('kind').value !== 'web';
    planningLabel.hidden = $('kind').value !== 'web' || profile.value !== 'custom' || runtimeProvider === 'mock';
    planningNote.hidden = planningMode.value === 'combined';
    planningNote.textContent=planningMode.value==='constrained'?'Route-bound Planning uses two additional model calls to constrain examples to declared API fields. All outputs require your approval.':'Focused Planning uses one additional model call to design the API after the requirements. Both outputs still need your approval.';
    $('idea-count').textContent = $('idea').value.length.toLocaleString() + ' / 4,000';
    $('mode-explanation').textContent = runtimeProvider === 'mock'
        ? 'Offline demo: submit the same brief as a new project to explore another workflow.'
        : $('kind').value === 'web' && profile.value === 'custom'
        ? 'Idea-to-code beta: AI writes your domain logic and interface. About 8 model calls before repairs/retries; review the plan, passing tests and browser source. Local single-user prototypes; no accounts, real payments or external services.'
        : $('kind').value === 'web' && profile.value === 'application'
        ? 'Describe your idea in your own words. Planning proposes its pages, data and main workflow for your review. Features outside the supported prototype scope are identified before building.'
        : $('kind').value === 'web' && profile.value === 'storefront'
        ? 'Interactive store: product cards, filters, cart, favourites and demo checkout. AI-selected specification plus a reviewed JavaScript/Python scaffold; no real payment.'
        : runtimeMeta?.web_build_mode === 'guided' && $('kind').value === 'web'
        ? 'Guided web mode: one collection with CRUD, filters and CSV, built with an AI-selected blueprint and reviewed scaffold.'
        : runtimeProvider === 'ollama' ? 'Local AI runs on this computer. Review the plan before any code is generated.' : '';
}

function releasePreview(session) {
    return api('/api/previews/' + session + '/close', {});
}

function canPreview(project) {
    return project?.kind === 'web' && project.delivery_ready &&
        (project.web_profile !== 'custom' || project.browser_source_review?.reviewed);
}

async function closePreview() {
    const session = previewSession;
    previewRequest += 1;
    previewSession = null;
    previewExpiresAt = 0;
    previewReady = false;
    fullWebsite.hidden=true;
    fullWebsite.removeAttribute('href');
    $('preview-frame').removeAttribute('src');
    $('preview-frame').hidden = true;
    $('close-preview').hidden = true;
    $('preview-empty').hidden = false;
    $('preview-status').textContent = 'Demo data is temporary. Opening a new preview starts a fresh session.';
    if (session) await releasePreview(session);
}

function leavePreview() {
    // The abandoned session expires automatically if background cleanup cannot reach the controller.
    closePreview().catch(() => {});
}

async function providerStatus() {
    if (!runtimeProvider) return;
    const root = $('provider-status');
    root.hidden = runtimeProvider === 'mock';
    if (runtimeProvider === 'mock') return;
    try {
        const status = await api('/api/provider-status');
        if (!status.can_call && status.state !== 'in_progress') {
            $('system-details').hidden = false;
            $('system-toggle').setAttribute('aria-expanded', 'true');
        }
        const local = status.execution_mode === 'local_model';
        $('provider-status-title').textContent = status.state === 'response_received' ? (local ? 'Local AI response received' : 'AI response received') : status.state === 'paused' ? 'Live AI paused' : (local ? 'Local AI · ' : 'Live AI · ') + status.state.replaceAll('_', ' ');
        $('provider-status-message').textContent = status.message;
        if (status.request_elapsed_seconds !== null && status.request_elapsed_seconds !== undefined) {
            $('provider-status-message').textContent += ` Elapsed: ${status.request_elapsed_seconds} seconds.`;
        }
        $('provider-status-usage').textContent = `${status.live_attempts_used} / ${status.live_attempt_limit} attempts reserved · ${status.live_attempts_remaining} remaining · ${status.validated_responses} validated responses. ` + (local ? 'Inference runs on this computer; cloud allowance is unchanged.' : 'Attempts include failures and retries; this is not a cash balance.');
        return status;
    } catch (e) {
        $('provider-status-title').textContent = 'AI status unavailable';
        $('provider-status-message').textContent = 'Refresh after restarting the updated server. Configuration alone does not verify AI access.';
        $('provider-status-usage').textContent = '';
        return {can_call: false, message: 'AI status cannot be checked. Restart the updated server before making requests.'};
    }
}

async function ensureProviderReady() {
    const status = await providerStatus();
    if (!status || !status.can_call) {
        if (runtimeProvider === 'mock') return;
        throw Error(status?.message || 'Wait until provider configuration has loaded.');
    }
}
const activeStates = new Set(['planning', 'queued', 'generating', 'testing', 'repairing', 'documenting']);
const labels = {
    planning: 'Planning',
    awaiting_approval: 'Awaiting approval',
    queued: 'Queued',
    generating: 'Generating code',
    testing: 'Running checks',
    repairing: 'Repairing defects',
    documenting: 'Writing guides',
    completed: 'Completed',
    blocked: 'Sandbox blocked',
    needs_review: 'Needs human review',
    superseded: 'Superseded'
};

function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
}

function clear(n) {
    n.replaceChildren();
    return n;
}

function error(message) {
    $('error').textContent = message;
    $('error').hidden = !message;
    if (!message) document.querySelectorAll('.action-error').forEach(node => node.remove());
}
function actionError(failure, button) {
    const target = button.closest('dialog[open],.tab-panel,#welcome') || (current && document.querySelector('.tab-panel:not([hidden])')) || $('welcome');
    const alert = el('div', undefined, 'error action-error');
    alert.setAttribute('role', 'alert');alert.tabIndex = -1;
    alert.append(el('p', failure.message, failure.code === 'worker_unavailable' ? undefined : 'action-error-message'));
    if (failure.status === 409 && current) {
        const refreshButton = el('button', 'Refresh current plan', 'secondary');refreshButton.type = 'button';
        refreshButton.onclick = async () => {
            refreshButton.disabled = true;
            try {
                await refresh(true);
                if (target.matches('dialog')) {
                    alert.querySelector('p').textContent = 'Current plan refreshed. Keep your draft here, or close this dialog to review the current plan.';
                    refreshButton.remove();
                } else {
                    alert.remove();document.querySelector('.tab[aria-selected="true"]')?.focus();
                }
                toast('Current plan refreshed. Review before acting again.');
            }
            catch (e) { alert.querySelector('p').textContent = e.message; }
            finally { refreshButton.disabled = false; }
        };
        alert.append(refreshButton);
    }
    target.append(alert);alert.focus();alert.scrollIntoView({block:'center'});
}
async function api(path, body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 30000);
    try {
    const request = {
        signal: controller.signal,
        method: body === undefined ? 'GET' : 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: body === undefined ? undefined : JSON.stringify(body)
    };
    let response;
    for(let attempt=0;attempt<2;attempt++) {
        try { response=await fetch(path,request);break; }
        catch(e) {
            if(attempt===0 && body===undefined && e instanceof TypeError) {
                await new Promise(resolve=>setTimeout(resolve,250));
            } else throw e;
        }
    }
    const data = await response.json();
    if (response.status === 401 && data.detail === 'Authentication required') {
        // Hosted pilot only: the signed-in session ended. Local workspaces never return this response.
        location.assign('/login');
    }
    if (!response.ok) {
        const failure = Error(typeof data.detail === 'string' ? data.detail : 'Please check the form fields and try again.');
        failure.status = response.status;
        failure.code = data.code;
        throw failure;
    }
    return data;
    } catch (e) {
        if (e.name === 'AbortError') throw Error('The server took too long to respond. Check that it is running, then refresh.');
        if (e instanceof TypeError) throw Error('Cannot reach the local server. Restart the project and try again.');
        throw e;
    } finally { clearTimeout(timer); }
}
async function action(button, fn) {
    if (busy) return;
    busy = true;
    $('manage-project').disabled = true;
    button.disabled = true;
    const original = button.textContent;
    button.textContent = 'Working…';
    error('');
    try {
        await fn();
        await refresh(true);
        await projects();
    } catch (e) {
        actionError(e, button);
    } finally {
        busy = false;
        $('manage-project').disabled = false;
        button.disabled = false;
        if (button.isConnected) button.textContent = original;
    }
}

function runReference(project) {
    return {run_id: project.run_id, version: project.plan_version, digest: project.plan_digest};
}

function empty(target, title, description) {
    clear(target);
    const box = el('div', undefined, 'card empty');
    box.append(el('h2', title), el('p', description));
    target.append(box);
}
async function projects() {
    const requested = ++projectListRequest;
    const filters = new URLSearchParams({q: $('project-search').value.trim(), archived: String($('project-scope').value === 'archived')});
    if ($('project-filter-kind').value) filters.set('kind', $('project-filter-kind').value);
    if ($('project-filter-state').value) filters.set('state', $('project-filter-state').value);
    const list = [];
    let more = false;
    while (list.length < visibleProjects) {
        const limit = Math.min(100, visibleProjects - list.length);
        filters.set('limit', String(limit));
        filters.set('offset', String(list.length));
        const page = await api('/api/projects?' + filters.toString());
        if (requested !== projectListRequest) return;
        list.push(...page);
        more = page.length === limit;
        if (!more) break;
    }
    $('project-count').textContent = String(list.length) + (more ? '+' : '');
    $('load-projects').hidden = !more;
    clear($('project-list'));
    if (!list.length) $('project-list').append(el('p', 'No projects match these filters.', 'muted small'));
    list.forEach(p => {
        const b = el('button', undefined, 'project-link' + (p.id === current ? ' selected' : ''));
        b.dataset.projectId = p.id;
        b.append(el('span', p.display_name || p.idea), el('small', labels[p.state] || p.state));
        b.onclick = () => openProject(p.id).catch(e => error(e.message));
        $('project-list').append(b);
    });
}
async function openProject(id) {
    library(false);
    leavePreview();
    current = id;
    selectedRun = null;
    selectedFile = null;
    $('copy-file').disabled = true;
    activateTab('plan');
    lastRevision = '';
    $('welcome').hidden = true;
    $('project-view').hidden = false;
    $('new-project').classList.remove('active');
    localStorage.setItem('agent-team-project', id);
    const link = new URL(window.location.href);
    link.searchParams.set('project', id);
    history.replaceState({}, '', link);
    error('');
    await refresh(true);
    await projects();
}
async function refresh(force = false) {
    if (!current) return;
    const requested = current;
    const requestedRun = selectedRun;
    const previousState = snapshot?.state;
    const data = await api('/api/projects/' + current + (selectedRun ? '?run_id=' + encodeURIComponent(selectedRun) : ''));
    if (current !== requested || selectedRun !== requestedRun) return;
    if (snapshot?.run_id !== data.run_id) {
        selectedFile = null;
        if (previewSession) leavePreview();
    }
    snapshot = data;
    const revision = JSON.stringify(data);
    if (!force && revision === lastRevision) return;
    lastRevision = revision;
    render(data);
    if (previousState !== data.state) await projects();
}

function badge(text, state) {
    return el('span', text, 'badge' + (['blocked', 'needs_review', 'failed', 'critical', 'high'].includes(state) ? ' warning' : state === 'passed' || state === 'completed' ? '' : ' subtle'));
}

function render(p) {
    const focused = document.activeElement, focusId = focused?.id;
    const selection = focused?.tagName === 'TEXTAREA' ? [focused.selectionStart, focused.selectionEnd] : null;
    $('breadcrumb').textContent = p.display_name || p.plan?.title || 'Project';
    $('project-title').textContent = p.display_name || p.plan?.title || 'Preparing your plan';
    $('project-idea').textContent = p.idea;
    $('project-kind').textContent = (p.kind === 'cli' ? 'COMMAND-LINE TOOL' : 'WEB APPLICATION') + ' · PLAN V' + p.plan_version + (p.archived ? ' · ARCHIVED' : '');
    const browserFailed = p.state === 'completed' && p.list_browser_evidence?.status === 'failed';
    const browserReviewNeeded = browserFailed || p.list_browser_check_pending;
    $('state-badge').textContent = browserReviewNeeded ? labels.needs_review : labels[p.state] || p.state;
    $('state-badge').className = 'badge' + (browserReviewNeeded || ['blocked', 'needs_review'].includes(p.state) ? ' warning' : activeStates.has(p.state) ? ' pulse' : '');
    $('download').hidden = false;
    $('download').setAttribute('aria-disabled', String(!p.files.length));
    $('download').href = '/api/projects/' + p.id + '/download?run_id=' + encodeURIComponent(p.run_id);
    $('mobile-download').hidden = !(p.custom_api_contract && p.build_strategy === 'custom' && p.delivery_ready);
    $('mobile-download').href = '/api/projects/' + p.id + '/mobile-download?run_id=' + encodeURIComponent(p.run_id);
    $('download').textContent = !p.files.length ? 'ZIP not ready' : p.delivery_ready ? 'Download ZIP ↓' : 'Download partial ZIP ↓';
    $('download').title = !p.files.length ? 'No source files have been generated yet. Review the project state.' : p.delivery_ready ? 'Save the source, tests and final guides as a ZIP file' : 'Save the available files and workflow evidence as a partial ZIP';
    $('run-alert').hidden = !p.error;
    $('run-alert').textContent = p.error;
    const sourcePending=p.web_profile==='custom'&&!p.browser_source_review?.reviewed;
    $('start-preview').disabled = !canPreview(p);
    $('show-web').hidden = $('start-preview').disabled;
    if (!previewSession) $('preview-status').textContent = p.kind === 'cli' ? 'This is a command-line prototype. Inspect or download its files instead.' : sourcePending&&p.state==='completed' ? 'Review the generated browser source in Plan & approval before opening this custom website.' : $('start-preview').disabled ? 'Preview unlocks after the build, executed passing checks and final guides are complete.' : ['application','storefront','custom'].includes(p.web_profile) ? 'Ready to preview. Demo data lasts one hour or 240 backend requests and is separate from downloaded source.' : 'Ready to preview. Demo data lasts ten minutes or forty requests and is separate from downloaded source.';
    renderNextStep(p);
    $('preview-empty').querySelector('p').textContent = p.web_profile === 'custom' ? 'Try the domain-specific behavior in your approved plan. AI-authored Python runs in Docker; reviewed browser assets use the separate preview origin. One hour or 240 backend requests.' : p.web_profile === 'application' ? 'Explore your generated pages, create related records, test validation and export CSV. Open the full website for the complete experience. One hour or 240 backend requests.' : p.web_profile === 'storefront' ? 'Try product details, cart, favourites and demo checkout. The isolated session lasts one hour or 240 backend requests.' : 'Create records, test the workflow and export data. Your demo session lasts ten minutes or forty requests.';
    clear($('run-version'));
    p.runs.slice().reverse().forEach(r => {
        const option = el('option', 'Version ' + r.version + ' · ' + (labels[r.state] || r.state));
        option.value = r.id;
        option.selected = r.id === p.run_id;
        $('run-version').append(option);
    });
    $('history-note').hidden = p.is_current;
    $('current-version').hidden = p.is_current;
    $('workflow-bar').hidden = !p.is_current;
    const stages = [['planning','Plan'], ['approval','Approval'], ['development','Development'], ['quality','Quality'], ['delivery','Delivery']];
    // Older snapshots have no completion metadata: do not infer completed work from a paused state.
    const phase = p.progress?.phase || (!p.plan || p.plan.clarifications?.length ? 'planning' : p.approved ? 'quality' : 'approval');
    const completed = p.progress?.completed || [];
    clear($('workflow-bar'));
    stages.forEach(([key, title], i) => {
        const step = el('div', String(i + 1).padStart(2, '0') + ' · ' + title,
            'workflow-step' + (completed.includes(key) ? ' done' : phase === key ? ' active' : ''));
        step.dataset.stage = key;
        if (phase === key && !completed.includes(key)) step.setAttribute('aria-current', 'step');
        $('workflow-bar').append(step);
    });
    renderPlan(p);
    renderFiles(p);
    renderQuality(p);
    renderActivity(p);
    const evidence = clear($('agent-evidence'));
    (p.agents || []).forEach(a => {
        const card = el('div', undefined, 'card agent-evidence-card');
        card.append(el('h3', a.name), badge(a.status.replaceAll('_', ' '), a.status), el('p', a.role, 'muted small'), el('p', a.output), el('small', a.event_count + ' recorded events'));
        if(a.skills?.length)card.append(el('p',a.skills.map(skill=>skill.id.replaceAll('-',' ')).join(' · '),'muted small'));
        evidence.append(card);
    });
    document.dispatchEvent(new CustomEvent('studio-project',{detail:p}));
    if (focused && !focused.isConnected) {
        const nextFocus = (focusId && $(focusId)) || document.querySelector('.tab[aria-selected="true"]');
        nextFocus?.focus({preventScroll:true});
        if (selection && nextFocus?.tagName === 'TEXTAREA') nextFocus.setSelectionRange(...selection);
    }
}

function canResumeGuides(p) {
    return p.state === 'needs_review' && p.is_current && !p.archived && p.approved && p.guide_attempt === null &&
        p.quality.some(q => q.attempt === p.repairs && q.status === 'passed' && q.executed);
}

function renderNextStep(p) {
    const steps = {
        planning: ['Your brief is with Planning', 'Requirements and a separate design are being prepared. You will review both before coding.', null],
        awaiting_approval: p.approved ? ['Your plan is approved', 'Start Development when you are ready. Quality will run the checks afterward.', 'Review & start'] : ['Review your plan', 'Read the requirements and design, then approve both or request changes.', 'Review plan'],
        queued: ['Your build is queued', 'Development will begin with the exact approved plan.', 'View activity'],
        generating: ['Development is building', 'Follow the recorded handoffs while your files are generated.', 'View activity'],
        repairing: ['Development is repairing defects', 'Quality found issues. Repairs stay within the two-cycle limit.', 'Review checks'],
        testing: ['Quality is checking your files', 'Generated code runs only in the isolated sandbox.', 'Review checks'],
        documenting: ['Quality is preparing delivery', 'The source passed checks. Final guides are being prepared and reviewed.', 'View activity'],
        completed: ['Your prototype is ready', 'Try the tested application or inspect the source and download the complete package.', p.kind === 'web' ? 'Try your application' : 'Explore files'],
        superseded: ['You are viewing an earlier version', 'This version is read-only. Its files and evidence are preserved.', 'Explore files'],
        blocked: p.recovery?.phase === 'backend'
            ? ['Backend checks need your attention', p.recovery.message, p.recovery.retryable ? 'Resume backend checks' : 'Review plan']
            : ['Checks need your attention', p.recovery?.message || 'Restore the sandbox, then resume the same checkpoint without resetting repairs.', 'Resume isolated checks'],
        needs_review: p.frontend_recovery?.retryable
            ? ['Backend checks passed', 'Review the frontend error, then resume from the tested backend.', 'Go to frontend recovery']
            : p.build_strategy === 'application' && canResumeGuides(p) && p.documentation_recoveries_remaining > 0
            ? ['Final guides are pending', 'The build passed its checks. Finish the guides from the tested files.', 'Go to guide recovery']
            : p.events.some(event => event.custom_quality_review) && p.progress?.phase === 'delivery'
            ? ['Final guides need review', 'Inspect the latest Quality review and the passing checks for this build.', 'Review checks']
            : ['Review before continuing', 'Read the recorded error and existing checkpoints. A changed plan needs fresh approval.', 'Review plan']
    };
    const step = p.web_profile==='custom'&&p.state==='completed'&&!p.browser_source_review?.reviewed
        ? ['Review generated browser source','Tests passed. Inspect the exact files, then explicitly approve the browser source for this isolated preview.','Review source']
        : p.state === 'completed' && p.list_browser_evidence?.status === 'failed'
        ? ['Browser check failed', 'Open Quality results to see which browser step failed.', 'Review checks']
        : p.list_browser_check_pending
        ? ['Browser check pending', 'Run Chromium on the reviewed preview to verify the workflow.', 'Review checks']
        : steps[p.state] || ['Review this project', 'Use the tabs below to inspect its state.', 'Explore files'];
    $('next-step-title').textContent = step[0];
    $('next-step-copy').textContent = p.archived ? 'Archived project. Restore it through Manage project to make changes.' : step[1];
    $('next-step-action').hidden = !step[2];
    $('next-step-action').textContent = step[2] || '';
    $('next-step-action').onclick = () => {
        const tab = step[2] === 'Try your application' ? 'preview' : step[2] === 'Explore files' ? 'files' : step[2] === 'Review checks' ? 'quality' : step[2] === 'View activity' ? 'activity' : 'plan';
        activateTab(tab, true);
        if (step[2] === 'Go to frontend recovery') {
            $('retry-frontend')?.focus();
            return;
        }
        if (step[2] === 'Go to guide recovery') {
            $('recover-guides')?.focus();
            return;
        }
        $('panel-' + tab).scrollIntoView({block:'start', behavior:'smooth'});
        if (tab === 'preview' && !previewSession) $('show-web').click();
    };
}

function renderPlan(p) {
    const root = clear($('plan-content'));
    const saved = savedRevisionDraft(p, drafts);if (saved) root.append(saved);
    if (!p.plan) {
        const partial=(p.planning_checkpoints||[]).filter(item=>item.validated&&item.complete_plan===false);
        if(partial.length){
            const card=el('section',undefined,'card');card.id='planning-partial';
            card.append(el('h2','Planning draft · incomplete'),el('p','These internal checkpoints are saved for review. API design must finish before approval or coding.','muted small'));
            for(const checkpoint of partial){
                if(!checkpoint.validated||checkpoint.complete_plan!==false)continue;
                const titles={planning:'Saved requirements draft',custom_api_routes:'Saved API routes draft',custom_api_cases:'Saved acceptance examples draft'};
                const details=el('details');details.append(el('summary',titles[checkpoint.stage]||'Saved API design draft'));
                const source=checkpoint.output||{};
                if(checkpoint.stage==='planning'&&Array.isArray(source.requirements)){
                    for(const requirement of source.requirements){const row=el('article',undefined,'coverage-source');row.append(el('h3',requirement.id+' · '+requirement.description),el('p',requirement.acceptance));details.append(row);}
                    if(source.design)details.append(el('p',source.design,'coverage-source'));
                }else details.append(el('pre',JSON.stringify(source,null,2),'contract-json'));
                card.append(details);
            }
            root.append(card);
        }
        const pending=el('div');root.append(pending);
        empty(pending, p.state === 'needs_review' ? 'Planning needs attention' : 'Planning your prototype', p.state === 'needs_review' ? p.error : 'Planning is preparing structured requirements and a separate design. No code is being generated.');
        if(p.state==='needs_review') pending.querySelector('p')?.setAttribute('data-raw-diagnostic','');
        if(p.api_edit_base){
            const base={...p,...p.api_edit_base};
            const source=base.plan.design.split('\n\nCustom API contract (custom-api-v2):\n')[1];
            if(source){
                const edit=el('button','Edit last valid API plan','secondary');edit.type='button';
                edit.onclick=()=>openCustomContractEditor(base,JSON.parse(source));
                pending.append(edit);
            }
        }
        if (p.is_current && !p.archived && p.state === 'needs_review') root.append(revisionForm(p));
        return;
    }
    const req = el('div', undefined, 'card');
    const meta = el('div', undefined, 'plan-meta');
    meta.append(badge('Version ' + p.plan_version), badge(p.approved ? 'Human approved' : 'Review required', p.approved ? 'passed' : 'blocked'));
    req.append(meta, el('h2', 'Requirements'), el('p', p.plan.summary, 'muted small plan-summary'));
    p.plan.requirements.forEach(r => {
        const row = el('div', undefined, 'requirement');
        const title = el('h3');
        title.append(el('bdi', r.id, 'requirement-id'), el('bdi', r.description));
        const acceptance = el('p');
        acceptance.append(el('strong', 'Acceptance criteria'), document.createTextNode(' '), el('bdi', r.acceptance));
        row.append(title, acceptance);
        req.append(row);
    });
    root.append(req);
    const design = el('div', undefined, 'card');
    design.append(el('h2', 'System design'));
    const marker='\n\nApplication design contract (application-v1):\n';
    const parts=p.plan.design.split(marker);
    let contract=null;
    if(parts.length===2){try{contract=JSON.parse(parts[1]);}catch{/* Display the exact design below if parsing fails. */}}
    design.append(el('p',contract?parts[0]:p.plan.design,'design-copy'));
    if(contract&&Array.isArray(contract.entities)){
        design.append(el('h3','Application contract · reviewed before coding'),el('p',`${contract.title} · ${contract.theme} theme · dashboard + ${contract.entities.length} collection pages`));
        if(contract.presentation)design.append(el('p',`${contract.presentation.style} · ${contract.presentation.typography} · ${contract.presentation.density||'comfortable'}`),el('p',contract.presentation.rationale));
        if(contract.experience){const x=contract.experience;design.append(el('h3','User experience'),el('p',`${x.mode} · ${x.audience}`,'design-copy'),el('p',x.primary_goal,'design-copy'),el('p',`${x.home_label} → ${x.primary_label} → ${x.primary_entity} (${x.primary_action||'browse'})`,'design-copy'));}
        const pages=el('div',undefined,'application-contract');
        for(const entity of contract.entities){
            const card=el('article',undefined,'contract-page');
            card.append(el('h4',entity.label+' · '+(entity.layout||'table')),el('p',entity.description));
            const wording=contract.experience?.entities?.find(entry=>entry.key===entity.key);if(wording)card.append(el('p',`${wording.create_label} · ${wording.empty_title}`));
            const fields=el('ul');
            for(const field of entity.fields||[]){
                const type=field.type||'text';let details=field.label+' ('+field.name+') · '+type+' · '+(field.required===false?'optional':'required');
                if(type==='choice')details+=' · '+(field.choices||[]).join(' / ');
                if(type==='reference')details+=' → '+field.reference;
                if(type==='number')details+=` · range ${field.minimum??0}–${field.maximum??1000000000}`;
                fields.append(el('li',details));
            }
            card.append(fields,el('p',entity.group_field?'Group by: '+entity.group_field:'No grouping'));
            card.append(el('p',(entity.unique_together||[]).length?'Unique combinations: '+entity.unique_together.map(group=>group.join(' + ')).join('; '):'No uniqueness rules'));
            card.append(el('p',`${(entity.seed_rows||[]).length} initial demo records`));pages.append(card);
        }
        design.append(pages);
        design.append(requirementCoverage(contract,p.plan.requirements));
        const exact=el('details'),summary=el('summary','Inspect exact versioned contract');exact.append(summary,el('pre',parts[1],'contract-json'));design.append(exact);
        if(p.is_current&&!p.archived&&!['planning','queued','generating','testing','repairing','documenting'].includes(p.state)){
            const edit=el('button','Edit application contract','secondary');edit.type='button';edit.id='edit-application-contract';
            edit.onclick=()=>openContractEditor(p,contract);design.append(edit);
        }
    }
    const shopMarker='\n\nStore catalogue contract (shop-v1):\n';
    const shopParts=p.plan.design.split(shopMarker);
    if(shopParts.length===2){
        let shop=null;try{shop=JSON.parse(shopParts[1]);}catch{/* The exact design text stays visible. */}
        design.querySelector('.design-copy').textContent=shopParts[0];
        if(shop&&Array.isArray(shop.products)){
            const money=c=>new Intl.NumberFormat(shop.language==='ar'?'ar-SA':'en-SA',{style:'currency',currency:'SAR'}).format(c/100);
            design.append(el('h3','Store catalogue · reviewed before coding'),
                el('p',`${shop.title} · ${shop.products.length} products · ${shop.categories.join(' · ')}`,'design-copy'),
                el('p',shop.tagline,'design-copy'));
            const grid=el('div',undefined,'catalogue-preview');
            if(shop.language==='ar')grid.dir='rtl';
            shop.products.forEach((product,index)=>{
                const card=el('article',undefined,'catalogue-item');
                const img=el('img');img.src=`/api/projects/${encodeURIComponent(p.id)}/catalogue/${index+1}.svg?run_id=${encodeURIComponent(p.run_id)}`;img.alt=product.title;img.loading='lazy';img.width=150;img.height=180;
                card.append(img,el('strong',product.title),el('span',product.category,'muted small'),el('span',money(product.price_cents),'catalogue-price'));
                if(product.variants.length)card.append(el('span',shop.variant_label+': '+product.variants.join(' · '),'muted small'));
                card.title=product.description;grid.append(card);
            });
            design.append(grid);
            const exact=el('details');exact.append(el('summary','Inspect exact versioned catalogue'),el('pre',shopParts[1],'contract-json'));design.append(exact);
        }
    }
    if (p.plan.assumptions.length) {
        design.append(el('h3', 'Assumptions & limitations'));
        const ul = el('ul', undefined, 'assumptions');
        p.plan.assumptions.forEach(a => ul.append(el('li', a)));
        design.append(ul);
    }
    root.append(design);
    if(p.web_profile==='custom'){
        const apiParts=p.plan.design.split('\n\nCustom API contract (custom-api-v2):\n');
        if(apiParts.length===2){
            let apiContract=null;try{apiContract=JSON.parse(apiParts[1]);}catch{/* Exact original design remains visible. */}
            if(apiContract){
                design.querySelector('.design-copy').textContent=apiParts[0];
                const contract=el('section',undefined,'custom-api-contract');contract.id='custom-api-contract';
                contract.append(el('h3','Approved API · backend first'),el('p','Review routes, field names and independent expected values before approval. Backend and browser evidence are separate.','muted small'));
                for(const endpoint of apiContract.endpoints){
                    const row=el('article',undefined,'coverage-card');row.append(el('strong',endpoint.method+' '+endpoint.path,'coverage-source'),el('p',endpoint.request.map(f=>f.name+': '+f.type).join(' · ')||'No request fields','coverage-source'),el('p','JSON: '+endpoint.response.map(f=>f.name+': '+f.type).join(' · '),'coverage-source'));contract.append(row);
                }
                const cases=el('details');cases.append(el('summary','Review ordered API acceptance cases'),el('pre',JSON.stringify(apiContract.cases,null,2),'contract-json'));
                contract.append(cases,el('p','Backend targets: '+apiContract.backend_requirement_ids.join(', '),'coverage-source'),el('p','Planned browser targets: '+apiContract.browser_requirement_ids.join(', '),'coverage-source'));design.append(contract);
                if(p.is_current&&!p.archived&&!activeStates.has(p.state)){
                    const edit=el('button','Edit API and acceptance examples','secondary');edit.type='button';edit.id='edit-custom-contract';
                    edit.onclick=()=>openCustomContractEditor(p,apiContract);contract.append(edit);
                }
            }
        }
        const info=el('section',undefined,'card custom-build-card');
        info.append(el('h2','Idea-to-code beta'),el('p','Development writes domain.py and the HTML, CSS and JavaScript for this approved idea. Quality independently writes tests. The platform supplies the WSGI envelope; no store or collection contract is substituted.','muted small'));
        if(p.custom_planning==='staged')info.append(el('p','Planning used separate requirements and API design stages. This is one agent; both outputs require approval.','muted small'));
        if(p.state==='completed'&&p.browser_source_review){
            info.append(el('p',p.browser_source_review.reviewed?'Browser source reviewed for these exact file hashes.':'Passing backend tests do not verify every browser interaction. Inspect all source files before allowing this preview.','muted small'));
            if(!p.browser_source_review.reviewed&&p.is_current&&!p.archived){
                const inspect=el('button','Inspect generated files','secondary');inspect.type='button';inspect.onclick=()=>activateTab('files',true);
                const check=el('input');check.type='checkbox';check.id='confirm-browser-review';
                const label=el('label',undefined,'approval-check');label.append(check,document.createTextNode('I reviewed the generated source and approve its browser assets for this isolated preview.'));
                const approve=el('button','Approve browser source','primary');approve.id='approve-browser-source';approve.type='button';approve.disabled=true;
                check.onchange=()=>{approve.disabled=!check.checked;};
                approve.onclick=()=>action(approve,async ()=>{
                    await api('/api/projects/'+p.id+'/review-browser-source',{run_id:p.run_id,version:p.plan_version,digest:p.browser_source_review.digest,reviewed_source:check.checked});
                    if (p.browser_check_mode) {
                        await refresh(true);
                        activateTab('quality', true);
                        await api('/api/projects/'+p.id+'/run-browser-check',{run_id:p.run_id});
                    }
                });
                info.append(inspect,label,approve);
            }
        }
        root.append(info);
    }
    if(p.plan.clarifications?.length){
        const review=el('div',undefined,'card clarification-card');
        review.append(el('h2','Planning needs your answers'),el('p','Resolve these questions in the Planning conversation before approving or building.'));
        const questions=el('ul',undefined,'clarification-questions');p.plan.clarifications.forEach(question=>questions.append(el('li',question)));review.append(questions);root.append(review);
        if(p.is_current&&!p.archived&&['application','custom'].includes(p.web_profile)&&!activeStates.has(p.state)){
            const clarify=el('button','Record reviewed answers without AI','secondary');clarify.type='button';clarify.id='review-clarifications';clarify.onclick=()=>openClarificationReview(p);review.append(clarify);
        }
    }
    if (!p.is_current || p.archived) return;
    if (p.state === 'awaiting_approval' && !p.plan.clarifications?.length) {
        const approval = el('div', undefined, 'card');
        approval.append(el('h2', p.approved ? 'Ready to build' : 'Your approval checkpoint'), el('p', 'Approval is bound to this exact plan version. Requesting changes invalidates previous approval.', 'muted small'));
        if (!p.approved) {
            const a = el('input'),
                b = el('input');
            a.type = b.type = 'checkbox';
            a.id = 'approve-requirements';
            b.id = 'approve-design';
            const approvalKey = p.id + ':' + p.plan_version + ':' + p.plan_digest;
            const checks = approvalDrafts.get(approvalKey) || [false, false];
            a.checked = checks[0];
            b.checked = checks[1];
            for (const [input, text] of [
                    [a, 'I approve the requirements and acceptance criteria.'],
                    [b, 'I approve the architecture and design.']
                ]) {
                const label = el('label', undefined, 'approval-check');
                label.append(input, document.createTextNode(text));
                approval.append(label);
            }
            const approve = el('button', 'Approve this plan', 'primary');
            approve.disabled = true;
            const update = () => {
                approvalDrafts.set(approvalKey, [a.checked, b.checked]);
                approve.disabled = !(a.checked && b.checked);
            };
            a.onchange = b.onchange = update;
            update();
            approve.onclick = () => action(approve, () => api('/api/projects/' + p.id + '/approve', {
                version: p.plan_version,
                digest: p.plan_digest,
                requirements_approved: a.checked,
                design_approved: b.checked
            }));
            approval.append(approve);
        } else {
            const build = el('button', 'Start development →', 'primary');
            build.onclick = () => action(build, async () => {
                await ensureProviderReady();
                return api('/api/projects/' + p.id + '/build', {checkpoint: runReference(p)});
            });
            approval.append(build);
        }
        approval.append(revisionForm(p));
        root.append(approval);
    } else if (p.state === 'blocked') {
        const card = el('div', undefined, 'card');
        const backend = p.recovery?.phase === 'backend';
        card.append(el('h2', backend ? 'Resume backend checks' : 'Resume isolated checks'), el('p', p.recovery?.message || 'Restore Docker and the sandbox image, then retry. This resumes the same attempt and does not reset the two-repair limit.', 'muted small'));
        if (p.recovery?.retryable !== false) {
            const retry = el('button', backend ? 'Retry backend checks' : 'Retry sandbox checks', 'primary');
            retry.id = 'retry-checks';
            retry.onclick = () => action(retry, () => api('/api/projects/' + p.id + '/build', {checkpoint: runReference(p)}));
            card.append(retry);
        }
        card.append(revisionForm(p));
        root.append(card);
    } else if (['needs_review', 'completed'].includes(p.state)) {
        if (p.state === 'needs_review' && p.frontend_recovery?.retryable) {
            const recovery = el('section', undefined, 'card');
            recovery.append(el('h2', 'Resume frontend generation'), el('p',
                'One retry reuses the tested backend and its tests. The new frontend still needs final checks and source review.', 'muted small'));
            if (p.error) {
                const diagnostic=el('p',p.error,'error');
                diagnostic.setAttribute('data-raw-diagnostic','');
                recovery.append(diagnostic);
            }
            const retry = el('button', 'Resume frontend only', 'primary');
            retry.id = 'retry-frontend';
            retry.onclick = () => action(retry, async () => {
                await ensureProviderReady();
                return api('/api/projects/' + p.id + '/retry-frontend', {
                    ...runReference(p),
                    review_note:'Explicit workspace request to regenerate frontend after reviewing the error; preserve verified backend and tests. This is not browser-source acceptance.'
                });
            });
            recovery.append(retry);
            root.append(recovery);
        }
        if (canResumeGuides(p)) {
            if (p.documentation_recoveries_remaining === 0) {
                root.append(el('p', 'Two documentation recoveries used; request a new plan version', 'muted small'));
            } else {
                const reviewed = p.build_strategy === 'application';
                const retry = el('button', reviewed ? 'Finish guides from tested files' : 'Resume final guides only', 'primary');
                retry.id = 'recover-guides';
                retry.onclick = () => action(retry, async () => {
                    if (!reviewed) await ensureProviderReady();
                    return api('/api/projects/' + p.id + '/resume-documentation', {
                        checkpoint: runReference(p), use_reviewed_guides: reviewed
                    });
                });
                const explanation = reviewed ? 'Quality verifies the tested files and prepares both guides without a model call.' :
                    'Tested source is preserved. This retries Quality documentation only, with at most two recoveries.';
                root.append(el('p', explanation, 'muted small'), retry);
            }
        }
        root.append(revisionForm(p));
    }
    if(p.plan.clarifications?.length)root.append(revisionForm(p));
}

function requirementCoverage(contract,requirements){
    const section=el('section',undefined,'requirement-coverage');section.id='requirement-coverage';
    const heading=el('div',undefined,'coverage-heading');heading.append(el('h3','Requirement coverage'));
    const traces=contract.traces||[];
    if(!traces.length){section.append(heading,el('p','This earlier design has no detailed mapping. Its approved files are preserved.','muted small'));return section;}
    heading.append(el('span',`${traces.length} / ${requirements.length}`,'coverage-count'));section.append(heading,el('p','Check where each requirement appears. Valid targets support review; acceptance tests run after approval.','muted small'));
    const labels={home:'Home',crud:'Create / edit / delete',search:'Search',filter:'Filter',sort:'Sort',csv:'CSV export',persistence:'Persistence',validation:'Input validation',relationships:'Related data',uniqueness:'Duplicate prevention',layout:'Page layout',preview:'Web preview',download:'Download ZIP',tests:'Acceptance tests',guides:'Final guides',scope:'Scope limits',unsupported:'Needs clarification'};
    const wrap=el('div',undefined,'coverage-scroll');wrap.tabIndex=0;wrap.setAttribute('role','region');wrap.setAttribute('aria-label','Requirement implementation map');
    const table=el('table',undefined,'coverage-table'),head=el('thead'),header=el('tr');
    for(const text of ['Requirement','Page','Behavior','Fields']){const th=el('th',text);th.scope='col';header.append(th);}head.append(header);table.append(head);
    const body=el('tbody');
    for(const trace of traces){for(const [index,target] of trace.targets.entries()){
        const row=el('tr');row.dataset.requirement=trace.requirement_id;
        const requirement=el('td'),id=el('strong',trace.requirement_id,'coverage-source');requirement.append(id);
        if(index===0){const source=requirements.find(item=>item.id===trace.requirement_id);if(source)requirement.append(el('small',source.description,'coverage-source'));}
        const page=contract.entities.find(item=>item.key===target.entity);
        row.append(requirement,el('td',page?page.label:'Platform',page?'coverage-source':undefined),el('td',labels[target.capability]||target.capability),el('td',(target.fields||[]).join(', ')||'—','coverage-source'));body.append(row);
    }}table.append(body);wrap.append(table);section.append(wrap);
    const cards=el('div',undefined,'coverage-cards');
    for(const trace of traces){const card=el('details',undefined,'coverage-card'),summary=el('summary'),source=requirements.find(item=>item.id===trace.requirement_id);summary.append(el('strong',trace.requirement_id,'coverage-source'));if(source)summary.append(el('span',source.description,'coverage-source'));card.append(summary);const list=el('ul');
        for(const target of trace.targets){const item=el('li'),page=contract.entities.find(entry=>entry.key===target.entity);item.append(el('strong',labels[target.capability]||target.capability),el('span',page?page.label:'Platform',page?'coverage-source':undefined));if(target.fields?.length)item.append(el('code',target.fields.join(', '),'coverage-source'));list.append(item);}card.append(list);cards.append(card);
    }section.append(cards);return section;
}

function openClarificationReview(project){
    $('clarification-review-dialog')?.remove();const dialog=el('dialog',undefined,'manage-dialog');dialog.id='clarification-review-dialog';dialog.setAttribute('aria-labelledby','clarification-review-title');
    const form=el('form'),heading=el('h2','Review unanswered questions');heading.id='clarification-review-title';
    form.append(heading,el('p','Use this only when your answers already match the displayed requirements and design. Edit the plan first if an answer changes behavior. This records your review without asking AI and requires fresh approval.','muted small'));
    form.append(el('p','Select the questions you can answer now. Unselected questions stay unresolved.','muted small'));
    const draftKey=project.id+':'+project.plan_version;
    const draft=clarificationDrafts.get(draftKey)||new Map();
    clarificationDrafts.set(draftKey,draft);
    const inputs=[];
    project.plan.clarifications.forEach((question,index)=>{
        const group=el('fieldset'),legend=el('legend',question,'clarification-answer-label');legend.dir='auto';group.append(legend);form.append(group);
        const eligible=project.clarification_review?.questions?.find(item=>item.question===question)?.reviewable;
        if(eligible===false){group.append(el('p','Edit the requirements or design to resolve this finding first.','muted small'));return;}
        const selected=el('input');selected.type='checkbox';selected.className='clarification-select';
        const state=draft.get(question)||{selected:false,answer:''};draft.set(question,state);selected.checked=state.selected;
        const choose=el('label',undefined,'approval-check');choose.append(selected,document.createTextNode('Answer this question'));group.append(choose);
        const label=el('label','Reviewed answer'),input=el('textarea');input.id='clarification-answer-'+index;
        input.required=selected.checked;input.disabled=!selected.checked;input.minLength=8;input.maxLength=1000;input.rows=3;input.dir='auto';input.value=state.answer;
        label.htmlFor=input.id;label.append(input);group.append(label);inputs.push({question,input,selected});
        selected.onchange=()=>{state.selected=selected.checked;input.required=selected.checked;input.disabled=!selected.checked;save.disabled=!inputs.some(item=>item.selected.checked);};
        input.oninput=()=>{state.answer=input.value;};
    });
    const confirm=el('input');confirm.type='checkbox';confirm.id='clarification-review-confirm';confirm.required=true;const label=el('label',undefined,'approval-check');label.append(confirm,document.createTextNode('These answers match the current requirements and design; I have reviewed both.'));form.append(label);
    const message=el('p',undefined,'error');message.hidden=true;message.setAttribute('role','alert');
    const actions=el('div',undefined,'manage-actions'),save=el('button','Save reviewed answers','primary'),cancel=el('button','Cancel','secondary');save.type='submit';save.disabled=!inputs.some(item=>item.selected.checked);cancel.type='button';cancel.onclick=()=>dialog.close();actions.append(save,cancel);form.append(message,actions);dialog.append(form);document.body.append(dialog);
    form.onsubmit=async event=>{event.preventDefault();save.disabled=true;message.hidden=true;error('');try{await api('/api/projects/'+project.id+'/resolve-clarifications',{version:project.plan_version,confirms_existing_plan:confirm.checked,answers:inputs.filter(item=>item.selected.checked).map(({question,input})=>({question,answer:input.value.trim()}))});dialog.close();approvalDrafts.clear();await refresh(true);await projects();}catch(failure){actionError(failure,save);}finally{save.disabled=!inputs.some(item=>item.selected.checked);}};
    dialog.showModal();(inputs[0]?.selected||cancel).focus();
}

function openCustomContractEditor(project,contract){
    $('custom-contract-dialog')?.remove();
    const dialog=el('dialog',undefined,'manage-dialog custom-contract-dialog');dialog.id='custom-contract-dialog';dialog.setAttribute('aria-labelledby','custom-contract-heading');
    const form=el('form'),heading=el('h2','Review your API and acceptance examples');heading.id='custom-contract-heading';
    form.append(heading,el('p','Edit exact requirements, architecture and expected results. Saving creates a new version requiring both approvals. No AI call occurs.','muted small'));
    const fields=[];
    function textarea(title,id,value,max=8000){
        const label=el('label',title),input=el('textarea');input.id=id;input.value=value;input.rows=3;input.maxLength=max;input.required=true;input.dir='auto';label.htmlFor=id;label.append(input);return {label,input};
    }
    const requirements=el('details');requirements.append(el('summary','Review requirement text'));
    const assumptions=textarea('Reviewed assumptions (JSON array)','custom-assumptions',JSON.stringify(project.plan.assumptions||[],null,2),10000);
    for(const item of project.plan.requirements){
        const row=el('fieldset',undefined,'custom-contract-requirement');row.append(el('legend',item.id,'coverage-source'));
        const description=textarea('Requirement',item.id+'-custom-description',item.description,2000),acceptance=textarea('Acceptance criteria',item.id+'-custom-acceptance',item.acceptance,2000);
        row.append(description.label,acceptance.label);requirements.append(row);fields.push({id:item.id,description:description.input,acceptance:acceptance.input});
    }
    const narrative=textarea('Architecture explanation','custom-design-narrative',project.plan.design.split('\n\nCustom API contract (custom-api-v2):\n')[0]);
    const summary=textarea('Project summary','custom-plan-summary',project.plan.summary,4000);
    summary.input.minLength=10;
    const source=textarea('Full API contract JSON','custom-api-json',JSON.stringify(contract,null,2),18000);source.input.rows=16;source.input.spellcheck=false;source.input.dir='ltr';
    const advanced=el('details');advanced.append(el('summary','Advanced API fields and routes'),source.label);
    const cases=el('section');cases.id='custom-api-case-editor';
    const message=el('div',undefined,'error');message.id='custom-contract-error';message.hidden=true;message.setAttribute('role','alert');
    const preview=el('button','Review API draft','secondary');preview.type='button';preview.id='review-custom-api-draft';
    const save=el('button','Save new API version','primary');save.type='submit';save.id='save-custom-contract';
    function issue(error){message.textContent=error;message.hidden=false;}
    function showCaseConflicts(draft){
        if(!Array.isArray(draft?.cases)||!Array.isArray(draft?.endpoints))return false;
        const matches=draft.cases.map(item=>item?.status>=400 && draft.endpoints.some(route=>
            route?.method===item.method && route.path===item.path && Array.isArray(route.response) &&
            route.response.some(field=>field && Object.hasOwn(item.expected||{},field.name))));
        if(!matches.includes(true))return false;
        const arabic=document.documentElement.lang==='ar';
        issue(arabic?'الأمثلة التالية تتوقع حقول نجاح مع رمز خطأ. صحّح رمز الحالة أو الاستجابة المتوقعة.':
            'These examples expect success fields with an error status. Correct the status or expected response.');
        const links=el('div',undefined,'manage-actions');
        matches.forEach((conflict,index)=>{
            if(!conflict)return;
            const button=el('button',arabic?`المثال ${index+1}`:`Example ${index+1}`,'secondary');button.type='button';
            button.onclick=()=>{
                const status=cases.querySelector(`#custom-case-status-${index}`);
                if(status&&!status.disabled){status.focus();return;}
                advanced.open=true;source.input.focus();
            };
            links.append(button);
        });
        message.append(links);
        return true;
    }
    function renderCases(){
        let draft;try{draft=JSON.parse(source.input.value);if(!Array.isArray(draft.cases)||draft.cases.length<2||draft.cases.length>8)throw Error();}
        catch{issue('Enter a valid API contract with two to eight ordered cases.');return;}
        cases.replaceChildren(el('h3','Ordered acceptance examples'),el('p','Cases share state in this order. Check independent expected values, including invalid-input preservation.','muted small'));
        draft.cases.forEach((item,index)=>{
            const row=el('fieldset',undefined,'custom-contract-case');row.append(el('legend',(index+1)+'. '+item.method+' '+item.path,'coverage-source'));
            const values=textarea('Request values (JSON strings)','custom-case-values-'+index,JSON.stringify(item.values||{},null,2),6000),expected=textarea('Expected response (JSON)','custom-case-expected-'+index,JSON.stringify(item.expected||{},null,2),6000);
            const statusLabel=el('label','Expected HTTP status'),status=el('select');status.id='custom-case-status-'+index;statusLabel.htmlFor=status.id;
            for(const code of [200,201,400,404,409,422]){const option=el('option',String(code));option.value=String(code);status.append(option);}status.value=String(item.status);statusLabel.append(status);
            const update=()=>{try{const edited=JSON.parse(source.input.value);edited.cases[index]={...edited.cases[index],values:JSON.parse(values.input.value),expected:JSON.parse(expected.input.value),status:Number(status.value)};source.input.value=JSON.stringify(edited,null,2);message.hidden=true;showCaseConflicts(edited);}
                catch{issue('Enter valid JSON in request values and expected response.');}};
            values.input.oninput=update;expected.input.oninput=update;status.onchange=update;
            row.append(values.label,expected.label,statusLabel,el('p',(item.requirement_ids||[]).join(', '),'coverage-source'));cases.append(row);
        });message.hidden=true;showCaseConflicts(draft);
    }
    source.input.oninput=()=>{for(const control of cases.querySelectorAll('textarea,select'))control.disabled=true;issue('Review the API draft to refresh its acceptance examples.');};preview.onclick=renderCases;
    const actions=el('div',undefined,'manage-actions'),cancel=el('button','Cancel','secondary');cancel.type='button';cancel.onclick=()=>dialog.close();actions.append(save,cancel);
    form.append(requirements,summary.label,assumptions.label,narrative.label,cases,advanced,preview,message,actions);dialog.append(form);document.body.append(dialog);
    form.onsubmit=async event=>{
        event.preventDefault();message.hidden=true;let apiContract,reviewedAssumptions;
        try{apiContract=JSON.parse(source.input.value);reviewedAssumptions=JSON.parse(assumptions.input.value);if(!Array.isArray(reviewedAssumptions)||reviewedAssumptions.length>20||reviewedAssumptions.some(item=>typeof item!=='string'))throw Error();for(const input of cases.querySelectorAll('textarea:not(:disabled)'))JSON.parse(input.value);}
        catch{issue('Enter valid JSON before saving.');return;}
        if(showCaseConflicts(apiContract))return;
        save.disabled=true;
        try{await api('/api/projects/'+project.id+'/revise-custom-contract',{version:project.plan_version,digest:project.plan_digest,api_contract:apiContract,design_narrative:narrative.input.value,
            summary:summary.input.value,assumptions:reviewedAssumptions,requirements:fields.map(item=>({id:item.id,description:item.description.value,acceptance:item.acceptance.value}))});
            dialog.close();approvalDrafts.clear();await refresh(true);await projects();toast('New API version saved. Review and approve both stages again.');}
        catch(error){issue(error.message);}finally{save.disabled=false;}
    };
    renderCases();dialog.showModal();narrative.input.focus();
}

function openContractEditor(project,contract){
    $('contract-editor-dialog')?.remove();
    const dialog=el('dialog',undefined,'manage-dialog');dialog.id='contract-editor-dialog';
    const form=el('form'),heading=el('h2','Clarify your application design');
    heading.id='contract-editor-title';dialog.setAttribute('aria-labelledby',heading.id);
    const note=el('p','Edit the JSON fields, layouts and rules below. Saving creates a new plan version and clears approval for the new build. No AI request or source execution occurs.','muted small');
    const narrativeLabel=el('label','Architecture explanation'),narrative=el('textarea');narrative.id='contract-design-narrative';narrative.rows=5;narrative.minLength=20;narrative.maxLength=8000;narrative.required=true;narrative.dir='auto';narrative.value=project.plan.design.split('\n\nApplication design contract (application-v1):\n')[0];narrativeLabel.htmlFor=narrative.id;narrativeLabel.append(narrative);
    const label=el('label','Application specification'),input=el('textarea');input.id='contract-editor-input';input.rows=18;input.spellcheck=false;input.value=JSON.stringify(contract,null,2);label.htmlFor=input.id;
    const visuals=el('fieldset',undefined,'presentation-choices');visuals.append(el('legend','Visual direction'));
    const controls={};
    for(const [key,title,values] of [['style','Interface style',[['','Keep the original runtime'],['editorial','Editorial · reading and catalogues'],['service','Service · appointments and operations'],['product','Product · focused workspaces'],['playful','Playful · creative ideas']]],['typography','Typography',[['humanist','Humanist · clear and familiar'],['serif','Serif · editorial reading'],['geometric','Geometric · expressive headings']]],['density','Content density',[['comfortable','Comfortable'],['compact','Compact']]]]){
        const row=el('label',title),select=el('select');select.id='presentation-'+key;
        for(const [value,text] of values){const option=el('option',text);option.value=value;select.append(option);}
        select.value=contract.presentation?.[key]||(key==='style'?'':key==='typography'?'humanist':'comfortable');controls[key]=select;row.append(select);visuals.append(row);
    }
    const rationaleLabel=el('label','Why this direction fits'),rationale=el('input');rationale.id='presentation-rationale';rationale.maxLength=240;rationale.value=contract.presentation?.rationale||'Selected to support this audience and its primary workflow.';rationaleLabel.append(rationale);visuals.append(rationaleLabel);
    const apply=el('button','Apply visual choices to draft','secondary');apply.type='button';apply.id='apply-presentation';visuals.append(apply);
    const message=el('p',undefined,'error');message.id='contract-editor-error';message.setAttribute('role','alert');message.hidden=true;
    const actions=el('div',undefined,'manage-actions'),save=el('button','Save new design version','primary'),cancel=el('button','Cancel','secondary');save.type='submit';cancel.type='button';cancel.onclick=()=>dialog.close();
    actions.append(save,cancel);form.append(heading,note,narrativeLabel,visuals,label,input,message,actions);dialog.append(form);document.body.append(dialog);
    apply.onclick=()=>{try{const draft=JSON.parse(input.value);if(controls.style.value)draft.presentation={version:'presentation-v1',style:controls.style.value,typography:controls.typography.value,density:controls.density.value,rationale:rationale.value};else delete draft.presentation;input.value=JSON.stringify(draft,null,2);message.hidden=true;toast('Visual choices added to your draft. Save and approve the new design before building.');}catch{message.textContent='Enter valid JSON before applying visual choices.';message.hidden=false;}};
    form.onsubmit=async event=>{event.preventDefault();message.hidden=true;let specification;try{specification=JSON.parse(input.value);}catch{message.textContent='Enter valid JSON before saving.';message.hidden=false;return;}
        save.disabled=true;error('');try{await api('/api/projects/'+project.id+'/revise-application-contract',{version:project.plan_version,specification,design_narrative:narrative.value});dialog.close();approvalDrafts.clear();await refresh(true);toast('New design version saved. Review and approve both stages again.');}
        catch(e){actionError(e,save);}finally{save.disabled=false;}
    };
    dialog.showModal();input.focus();
}

function savedRevisionDraft(p, entries) {
    const saved = [...entries].filter(([key, value]) => key.startsWith(p.id + ':') && Number(key.split(':')[1]) < p.plan_version && value.trim()).at(-1);
    if (!saved) return null;
    const card = el('details', undefined, 'card saved-revision-draft'), input = el('textarea');
    card.append(el('summary', 'Saved revision draft from version ' + saved[0].split(':')[1]));
    input.value = saved[1];input.readOnly = true;input.dir = 'auto';input.setAttribute('aria-label', 'Saved revision feedback');
    card.append(input, el('p', 'Review this draft against the current plan before sending new feedback.', 'muted small'));return card;
}

function revisionForm(p) {
    const details = el('details', undefined, 'revision');
    details.append(el('summary', 'Request a new plan version'));
    const textarea = el('textarea');
    textarea.id = 'revision-feedback';textarea.dir = 'auto';
    textarea.placeholder = 'Describe what should change or clarify your requirements…';
    textarea.maxLength = 3000;
    textarea.rows = 3;
    const key = p.id + ':' + p.plan_version;
    textarea.value = drafts.get(key) || '';
    textarea.oninput = () => drafts.set(key, textarea.value);
    textarea.setAttribute('aria-label', 'Plan revision feedback');
    const button = el('button', 'Send to Planning', 'secondary');
    button.onclick = () => action(button, async () => {
        if (textarea.value.trim().length < 5) throw Error('Add at least five characters of revision feedback.');
        await ensureProviderReady();
        await api('/api/projects/' + p.id + '/revise', {
            version: p.plan_version,
            feedback: textarea.value.trim()
        });
        drafts.delete(key);
        selectedFile = null;
    });
    details.append(textarea, button);
    return details;
}

function renderFiles(p) {
    const list = clear($('file-list'));
    if (!p.files.length) {
        list.append(el('p', 'No files generated yet.', 'muted small'));
        return;
    }
    const latest = p.files.filter(f => f.attempt === p.repairs || f.attempt === p.guide_attempt || f.id === selectedFile);
    latest.forEach(f => {
        const b = el('button', f.path, 'file-button' + (selectedFile === f.id ? ' selected' : ''));
        b.onclick = () => openArtifact(p, f);
        list.append(b);
    });
    if (!selectedFile) {
        $('file-heading').textContent = 'Select a file';
        $('file-content').textContent = 'Choose a generated file to inspect its contents. Source code is displayed as text and is never executed here.';
    }
}

async function openArtifact(p, f) {
    selectedFile = f.id;activateTab('files', true);
    $('copy-file').disabled = true;
    const project = current, run = selectedRun;
    $('file-heading').textContent = f.path + ' · ' + f.size + ' bytes · attempt ' + f.attempt;
    $('file-content').textContent = 'Loading file…';
    try {
        const data = await api('/api/files/' + f.id);
        if (current !== project || selectedRun !== run || snapshot?.run_id !== p.run_id || selectedFile !== f.id) return;
        $('file-content').textContent = data.content;$('copy-file').disabled = false;renderFiles(p);
    } catch (e) {
        if (current !== project || selectedRun !== run || snapshot?.run_id !== p.run_id || selectedFile !== f.id) return;
        $('file-content').textContent = e.message;actionError(e, $('file-content'));
    }
}

function qualityEvidence(p, q, card, backendOnly = false) {
    const report = q.defect_report;
    const bound = report?.run_id === p.run_id && report.attempt === q.attempt;
    const metadata = el('p', `Run ${p.run_id} · plan V${p.plan_version} · attempt ${q.attempt}`, 'quality-metadata');
    metadata.dir = 'ltr';card.append(metadata);
    const ul = el('ul', undefined, 'quality-findings');
    for (const finding of q.findings || []) {
        const row = el('li'), severity = badge((finding.severity || 'unknown').toUpperCase(), finding.severity);
        severity.classList.add('finding-severity');
        row.append(severity, el('span', finding.message, 'finding-message'));
        const reported = bound && report.findings?.find(item => item.message === finding.message && item.severity === finding.severity);
        const ids = (reported?.requirement_ids || []).filter(id => p.plan?.requirements.some(requirement => requirement.id === id));
        row.append(el('small', ids.length ? ids.join(', ') : 'Requirement link: unmapped', 'finding-trace'));
        ul.append(row);
    }
    card.append(ul);
    const manifest = backendOnly ? q.files : bound ? report.artifacts : null;
    if (!Array.isArray(manifest)) { card.append(el('p', 'No recorded artifact manifest in this legacy evidence.', 'muted small'));return; }
    const details = el('details', undefined, 'quality-artifacts');details.append(el('summary', 'Recorded artifact references'));
    for (const record of manifest) {
        const item = el('div', undefined, 'quality-artifact');
        const file = !backendOnly && p.files.find(file => file.attempt === q.attempt && file.path === record.path && file.sha256 === record.sha256);
        if (file) {
            const open = el('button', file.path, 'secondary quality-artifact-open artifact-path');open.type = 'button';
            open.onclick = () => openArtifact(p, file);item.append(open);
        } else item.append(el('span', record.path, 'artifact-path'));
        item.append(el('code', record.sha256, 'artifact-hash'));details.append(item);
    }
    if (bound && report.log_sha256) details.append(el('p', 'Recorded log SHA-256: ' + report.log_sha256, 'artifact-hash'));
    card.append(details);
}

function renderQuality(p) {
    const root = clear($('quality-content'));
    const browserEvidenceOrigin = {
        workspace_chromium: 'Run by the workspace Chromium runner.',
        external_report: 'Result submitted by an external test runner.',
        legacy_record: 'Saved browser result; its runner was not recorded.'
    };
    const latestReview = p.events.findLast(event => event.custom_quality_review)?.custom_quality_review;
    if (latestReview) root.append(renderSourceReview(latestReview, 'latest'));
    if (p.is_current && !p.archived && p.browser_check_mode && p.browser_source_review?.reviewed) {
        const card = el('section', undefined, 'card');
        const run = el('button', 'Run Chromium check', 'secondary');
        run.type = 'button';
        run.onclick = () => action(run, () => api('/api/projects/' + p.id + '/run-browser-check', {run_id:p.run_id}));
        card.append(run);
        root.append(card);
    }
    if (p.list_browser_evidence) {
        const evidence = p.list_browser_evidence;
        const booking = evidence.mode === 'booking';
        const planned = evidence.mode === 'create_list';
        const details = {
            layout: booking ? 'Expected the time control to offer exactly 09:00, 10:00 and 11:00 as choices.' : 'Expected the approved entry form and list.',
            save: 'The initial save did not succeed.',
            appearance: booking ? 'The save succeeded, but the selected slot was not marked booked in the availability list.' : 'The save succeeded, but the new record did not appear in the list.',
            rejection: booking ? 'Expected a duplicate slot to return 409 and show an alert.' : 'Expected the approved blank-input alert to replace the previous feedback.',
            preservation: 'The existing list changed after the rejected request.',
            all: booking ? 'The booking appeared without reload. A duplicate slot was rejected and the list was preserved.'
                : 'The item appeared without reload. Blank input was rejected and the list was preserved.'
        };
        const card = el('section', undefined, 'card');
        card.append(el('h2', planned ? 'Browser acceptance from plan' : booking ? 'Booking browser check' : 'Task list browser check'),
            badge(evidence.status.toUpperCase(), evidence.status), el('p', details[evidence.check]),
            el('p', browserEvidenceOrigin[evidence.origin] || browserEvidenceOrigin.legacy_record, 'muted small'));
        if (evidence.requirements?.length) card.append(el('p', evidence.requirements.join(', '), 'muted small'));
        root.append(card);
    }
    if (p.quiz_browser_evidence) {
        const evidence = p.quiz_browser_evidence;
        const details = {
            question: 'Expected one question with the correct progress indicator.',
            score: 'Expected a score of 2 out of 3.',
            restart: 'Expected restart to clear answers and return to question one.',
            all: 'One question at a time, score 2/3, and restart verified.'
        };
        const card = el('section', undefined, 'card');
        card.append(el('h2', 'Quiz browser check'), badge(evidence.status.toUpperCase(), evidence.status),
            el('p', details[evidence.check]),
            el('p', browserEvidenceOrigin[evidence.origin] || browserEvidenceOrigin.legacy_record, 'muted small'));
        root.append(card);
    }
    for(const q of p.backend_quality||[]){
        const card=el('section',undefined,'card backend-check-card');card.append(el('h2','Backend API checks'),badge(q.status.toUpperCase(),q.status),el('p','Backend only · browser acceptance pending','muted small'),el('p',`${q.executed?'Executed':'Not executed'} · ${q.backend} · attempt ${q.attempt}`,'coverage-source'));
        qualityEvidence(p,q,card,true);
        if(q.failed_backend_cases?.length){
            const failures=el('section');failures.append(el('h3','Failed API examples'));
            for(const failure of q.failed_backend_cases){
                const row=el('div',undefined,'quality-artifact');
                row.append(el('strong',failure.suite==='approved'?'Approved example':'Independent Quality example'));
                const route=el('p',`#${failure.case+1} · ${failure.method} ${failure.path} · ${failure.field}`,'coverage-source');route.dir='ltr';row.append(route);
                for(const [label,value] of [['Request inputs',failure.inputs],['Expected value',failure.expected],['Actual value',failure.actual]]){
                    const data=el('code',JSON.stringify(value));data.dir='ltr';
                    const line=el('p');line.append(el('strong',label),document.createTextNode(' · '),data);row.append(line);
                }
                failures.append(row);
            }
            card.append(failures);
        }
        if(q.log){
            const log=el('details');log.append(el('summary','Full test log'),el('pre',q.log,'quality-log'));card.append(log);
        }
        root.append(card);
    }
    if (!p.quality.length) {
        const target=p.backend_quality?.length?el('div'):root;
        empty(target, p.backend_quality?.length?'Final acceptance checks pending':'Checks have not run yet',p.backend_quality?.length?'Backend evidence above is partial. Full build checks and browser review are still required.':'Quality results appear after development. Completion requires executed and passing sandbox checks.');
        if(target!==root)root.append(target);
        return;
    }
    p.quality.forEach(q => {
        const card = el('div', undefined, 'card');
        const heading = el('div', undefined, 'quality-heading');
        heading.append(el('h2', q.attempt === 0 ? 'Initial build checks' : 'Repair cycle ' + q.attempt + ' checks'), badge(q.status.toUpperCase(), q.status));
        card.append(heading, el('p', (q.executed ? 'Executed' : 'Not executed') + ' · ' + q.backend + (q.exit_code !== null ? ' · exit ' + q.exit_code : ''), 'muted small'));
        if(q.scope==='backend_and_static_source')card.append(el('p','Backend and static source checks · browser acceptance pending','muted small'));
        qualityEvidence(p,q,card);
        if (q.log) card.append(el('pre', q.log, 'quality-log'));
        root.append(card);
    });
}

const qualityReviewChrome = {
    title: ['Quality source and guide review', 'مراجعة الجودة للمصدر والأدلة'],
    passed: ['Quality reports ready; delivery gates still apply.', 'تقرير الجودة: جاهزة؛ تظل شروط التسليم مطلوبة.'],
    blocked: ['Needs resolution', 'تحتاج معالجة'],
    requirements: ['Reviewed requirements', 'المتطلبات التي شملتها المراجعة'],
    findings: ['Review blockers', 'عوائق المراجعة'],
    pending: ['Browser checks pending at this review', 'فحوص المتصفح المعلّقة وقت المراجعة'],
    boundary: ['Browser-source approval is still a separate human review.', 'اعتماد مصدر المتصفح ما زال مراجعة بشرية مستقلة.'],
    clipped: ['Only the bounded review excerpt is shown.', 'يُعرض مقتطف المراجعة ضمن الحد المسموح.']
};
function reviewChrome(key, tag = 'p') {
    const node = el(tag);
    node.dataset.qualityReviewLabel = key;
    node.textContent = qualityReviewChrome[key][document.documentElement.lang === 'ar' ? 1 : 0];
    return node;
}
// Workspace language changes apply to chrome only; the review's original artifact text remains untouched.
let qualityReviewLanguage = document.documentElement.lang;
new MutationObserver(() => {
    const language = document.documentElement.lang;
    if (language === qualityReviewLanguage) return;
    qualityReviewLanguage = language;
    const index = language === 'ar' ? 1 : 0;
    document.querySelectorAll('[data-quality-review-label]').forEach(node => {
        const labels = qualityReviewChrome[node.dataset.qualityReviewLabel];
        if (labels) node.textContent = labels[index];
    });
}).observe(document.documentElement, {attributes: true, attributeFilter: ['lang']});

function renderSourceReview(review, index) {
    const card = el('section', undefined, 'card source-consistency-review');
    const title = reviewChrome('title', 'h4');
    title.id = 'source-consistency-review-' + index;
    card.setAttribute('aria-labelledby', title.id);
    card.append(title, reviewChrome(review.ready === true && !(review.blockers || []).length ? 'passed' : 'blocked'));
    const ids = Array.isArray(review.requirement_ids) ? review.requirement_ids.filter(id => typeof id === 'string') : [];
    if (ids.length) {
        const requirements = el('p', undefined, 'quality-metadata');
        requirements.append(reviewChrome('requirements', 'strong'), document.createTextNode(': '));
        const values = el('bdi', ids.slice(0, 20).map(id => id.slice(0, 80)).join(', '));
        values.dir = 'auto'; requirements.append(values); card.append(requirements);
    }
    const blockers = Array.isArray(review.blockers) ? review.blockers.filter(value => typeof value === 'string') : [];
    const pending = Array.isArray(review.pending_browser_checks) ? review.pending_browser_checks.filter(value => typeof value === 'string') : [];
    for (const [label, messages] of [['findings', blockers], ['pending', pending]]) {
        if (!messages.length) continue;
        card.append(reviewChrome(label, 'h5'));
        const list = el('ul');
        messages.slice(0, 8).forEach(message => {
            const item = el('li', message.slice(0, 1000), 'finding-message');
            item.dir = 'auto'; list.append(item);
        });
        card.append(list);
    }
    if (ids.length > 20 || ids.some(id => id.length > 80) || [blockers, pending].some(messages =>
        messages.length > 8 || messages.some(message => message.length > 1000))) {
        card.append(reviewChrome('clipped'));
    }
    card.append(reviewChrome('boundary'));
    return card;
}

function renderActivity(p) {
    const root = clear($('activity-list'));
    p.events.forEach((e, index) => {
        const li = el('li');
        const time = el('time', new Date(e.time).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit'
        }));
        time.dateTime = e.time;
        li.append(el('strong', e.agent), time, el('p', e.message));
        if (e.custom_quality_review && typeof e.custom_quality_review === 'object') {
            li.append(renderSourceReview(e.custom_quality_review, index));
        }
        root.append(li);
    });
    const usage = clear($('usage-content'));
    if (p.calls.length) {
        usage.append(el('h3', 'Provider call evidence · all project versions'));
        const table = el('table', undefined, 'usage-table');
        const tr = el('tr');
        ['Agent', 'Provider / model', 'Tokens', 'Latency', 'Outcome'].forEach(t => tr.append(el('th', t)));
        table.append(tr);
        p.calls.forEach(c => {
            const row = el('tr');
            [c.agent, c.provider + ' / ' + c.model, c.tokens, c.latency_ms + ' ms', c.outcome].forEach(t => row.append(el('td', String(t))));
            table.append(row);
        });
        usage.append(table);
    }
}
$('idea-form').onsubmit = e => {
    e.preventDefault();
    const button = $('create-button');
    action(button, async () => {
        await ensureProviderReady();
        const key = $('idea-form').dataset.requestKey || crypto.randomUUID();
        $('idea-form').dataset.requestKey = key;
        const data = await api('/api/projects', {
            idea: $('idea').value.trim(),
            kind: $('kind').value,
            web_profile: $('kind').value === 'web' ? profile.value : 'collection',
            custom_api_contract:$('kind').value==='web'&&profile.value==='custom',
            custom_planning:$('kind').value==='web'&&profile.value==='custom'?planningMode.value:'combined',
            request_key: key
        });
        delete $('idea-form').dataset.requestKey;
        document.dispatchEvent(new CustomEvent('studio-created'));
        await openProject(data.id);
    });
};
for (const id of ['idea', 'kind']) $(id).addEventListener('input', () => delete $('idea-form').dataset.requestKey);
$('new-project').onclick = () => {
    planningMode.value='combined';
    profile.value=runtimeProvider==='mock'?'collection':'application';
    delete $('idea-form').dataset.requestKey;
    ideaHelp();
    document.dispatchEvent(new CustomEvent('studio-reset'));
    library(false);
    leavePreview();
    current = null;
    selectedRun = null;
    snapshot = null;
    lastRevision = '';
    $('welcome').hidden = false;
    $('project-view').hidden = true;
    $('breadcrumb').textContent = 'New project';
    $('new-project').classList.add('active');
    $('idea').focus();
    localStorage.removeItem('agent-team-project');
    history.replaceState({}, '', window.location.pathname);
    error('');
    projects().catch(e => error(e.message));
};
async function selectRun(run) {
    leavePreview();
    selectedRun = run;
    selectedFile = null;
    $('copy-file').disabled = true;
    lastRevision = '';
    $('file-heading').textContent = 'Select a file';
    $('file-content').textContent = 'Choose a file from this version.';
    error('');
    try { await refresh(true); } catch (e) { error(e.message); }
}
$('run-version').onchange = () => selectRun($('run-version').value);
$('current-version').onclick = () => selectRun(null);
$('web-sample').onclick = async () => {
    try {
        const sample = (await api('/api/samples'))[0];
        $('idea').value = sample.idea;
        $('kind').value = sample.kind;
        profile.value = 'collection';
        delete $('idea-form').dataset.requestKey;
        $('idea').setSelectionRange(0,0);
        $('idea').focus({preventScroll:true});
        $('idea').scrollTop = 0;
        ideaHelp();
        $('idea').dispatchEvent(new Event('input',{bubbles:true}));
        toast('StudyBoard brief added. Review it, then create your project.');
    } catch (e) { error(e.message); }
};
async function startPreview(button) {
    if (busy || !lastRevision || snapshot?.id !== current || !canPreview(snapshot)) return;
    const project = current, run = snapshot.run_id;
    activateTab('preview');
    $('panel-preview').scrollIntoView({block:'start', behavior:'smooth'});
    await action(button, async () => {
        const closing = closePreview();
        const request = previewRequest;
        const stillSelected = () => request === previewRequest && current === project && snapshot?.run_id === run;
        try {
            await closing;
            if (!stillSelected()) return;
            const result = await api('/api/projects/' + project + '/preview', {run_id: run});
            if (!stillSelected()) {
                // Navigation can finish before the server creates the session. Release that unused slot.
                await releasePreview(result.session_id).catch(() => {});
                return;
            }
            previewSession = result.session_id;
            previewExpiresAt = Date.now() + result.expires_in_seconds * 1000;
            previewRequestLimit = result.request_limit || 40;
            $('preview-frame').setAttribute('sandbox', result.interactive ? 'allow-scripts allow-same-origin allow-forms allow-downloads' : 'allow-forms allow-same-origin allow-downloads');
            $('preview-status').textContent = 'Starting the isolated application…';
            $('preview-empty').hidden = true;
            $('preview-frame').src = result.url;
            fullWebsite.href=result.url;
            fullWebsite.hidden=!result.interactive;
            $('preview-frame').hidden = false;
            $('close-preview').hidden = false;
        } catch (e) {
            if (stillSelected()) throw e;
        }
    });
    $('start-preview').disabled = !canPreview(snapshot);
}
$('start-preview').onclick = () => startPreview($('start-preview'));
$('show-web').onclick = () => startPreview($('show-web'));
async function downloadProject(event) {
    event.preventDefault();
    if (!lastRevision || snapshot?.id !== current) return;
    if (!snapshot?.files.length) {
        error('No files have been generated for this version yet. ' + (snapshot?.error || 'Finish planning, approve the plan and run Development first.'));
        return;
    }
    const link = event.currentTarget;
    if (link.dataset.loading) return;
    const url = link.href;
    const filename = (link.id === 'mobile-download' ? 'mobile-' : 'project-') + snapshot.run_id + '.zip';
    link.dataset.loading = 'true';
    link.setAttribute('aria-busy', 'true');
    error('');
    try {
        const response = await fetch(url, {signal:AbortSignal.timeout(30000)});
        if (!response.ok) {
            const data = await response.json();
            throw Error(typeof data.detail === 'string' ? data.detail : 'ZIP export failed. Review the project files and try again.');
        }
        if (!response.headers.get('content-type')?.includes('application/zip')) throw Error('The server did not return a ZIP file. Refresh and try again.');
        const blob = await response.blob();
        if (!blob.size) throw Error('The ZIP export was empty. Review its checkpoint.');
        const objectURL = URL.createObjectURL(blob);
        const save = document.createElement('a');
        save.href = objectURL;
        save.download = filename;
        document.body.append(save);
        save.click();
        save.remove();
        setTimeout(() => URL.revokeObjectURL(objectURL), 60000);
        toast('ZIP sent to your browser downloads. Check its download list.');
    } catch(e) {
        error(e.name === 'TimeoutError' ? 'ZIP export timed out. Check that the local server is running.' : e.message);
    } finally {
        delete link.dataset.loading;
        link.removeAttribute('aria-busy');
    }
}
$('download').onclick = downloadProject;
$('mobile-download').onclick = downloadProject;
$('close-preview').onclick = () => closePreview().catch(e => error(e.message));
for (const [state, label] of Object.entries(labels)) {
    if (state === 'superseded') continue;
    const option = el('option', label); option.value = state;
    $('project-filter-state').append(option);
}
let searchTimer;
$('project-search').oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { visibleProjects = 25; projects().catch(e => error(e.message)); }, 250);
};
for (const id of ['project-scope', 'project-filter-kind', 'project-filter-state']) $(id).onchange = () => {
    visibleProjects = 25;
    projects().catch(e => error(e.message));
};
$('load-projects').onclick = () => { visibleProjects += 25; projects().catch(e => error(e.message)); };
$('manage-project').onclick = () => {
    if (!snapshot) return;
    $('manage-name').value = snapshot.display_name || '';
    $('archive-project').textContent = snapshot.archived ? 'Restore project' : 'Archive project';
    $('archive-project').disabled = busy || activeStates.has(snapshot.project_state || snapshot.state);
    $('delete-project').disabled = $('archive-project').disabled;
    $('project-dialog').showModal();
};
$('close-project-dialog').onclick = () => $('project-dialog').close();
$('manage-form').onsubmit = e => {
    e.preventDefault();
    const project = current;
    action($('save-project-name'), async () => {
        await api('/api/projects/' + project + '/organize', {display_name: $('manage-name').value.trim() || null});
        $('project-dialog').close();
    });
};
$('archive-project').onclick = () => {
    const project = current, archived = !snapshot.archived;
    action($('archive-project'), async () => {
        await api('/api/projects/' + project + '/organize', {archived});
        $('project-dialog').close();
        $('project-scope').value = archived ? 'archived' : 'workspace';
        $('project-search').value = '';
        $('project-filter-kind').value = $('project-filter-state').value = '';
        visibleProjects = 25;
    });
};
$('delete-project').onclick = () => {
    const project = current;
    const confirmation = document.documentElement.lang === 'ar'
        ? 'تحذف هذا المشروع وخططه وملفاته نهائيًا؟ لا يمكن التراجع عن الحذف.'
        : 'Permanently delete this project, its plans and its files? This cannot be undone.';
    if (!window.confirm(confirmation)) return;
    $('project-dialog').close();
    action($('delete-project'), async () => {
        await api('/api/projects/' + project + '/delete', {});
        $('new-project').click();
    });
};
const tabs = [...document.querySelectorAll('.tab')];
tabs.forEach((tab, index) => {
    tab.id = 'tab-' + tab.dataset.tab;
    tab.setAttribute('aria-controls', 'panel-' + tab.dataset.tab);
    $('panel-' + tab.dataset.tab).setAttribute('aria-labelledby', tab.id);
    tab.onclick = () => activateTab(tab.dataset.tab);
    tab.onkeydown = event => {
        if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault();
        const direction = document.documentElement.dir === 'rtl' ? -1 : 1;
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length-1 : (index + (event.key === 'ArrowRight' ? direction : -direction) + tabs.length) % tabs.length;
        activateTab(tabs[next].dataset.tab, true);
    };
});
activateTab('plan');
$('system-toggle').onclick = () => {
    const open = $('system-details').hidden;
    $('system-details').hidden = !open;
    $('system-toggle').setAttribute('aria-expanded', String(open));
};
$('toggle-sidebar').onclick = () => library(!document.body.classList.contains('library-open'));
$('sidebar-overlay').onclick = () => { library(false); $('toggle-sidebar').focus(); };
document.addEventListener('keydown', event => {
    const dialog = document.querySelector('dialog[open]');
    if (event.key === 'Tab' && dialog) {
        const nodes = [...dialog.querySelectorAll('button,input,select,textarea,summary,[tabindex]')]
            .filter(node => !node.disabled && node.tabIndex >= 0 && node.getClientRects().length);
        if (!nodes.length) { event.preventDefault();dialog.focus();return; }
        if (event.shiftKey && (document.activeElement === nodes[0] || !dialog.contains(document.activeElement))) {
            event.preventDefault();nodes.at(-1).focus();
        } else if (!event.shiftKey && (document.activeElement === nodes.at(-1) || !dialog.contains(document.activeElement))) {
            event.preventDefault();nodes[0].focus();
        }
        return;
    }
    if (event.key === 'Escape' && document.body.classList.contains('library-open')) { library(false); $('toggle-sidebar').focus(); }
    if (event.key === 'Tab' && document.body.classList.contains('library-open')) {
        const nodes = [...$('project-library').querySelectorAll('a,button,input,select')].filter(n => !n.disabled && n.getClientRects().length);
        if (!nodes.length) return;
        if (event.shiftKey && document.activeElement === nodes[0]) { event.preventDefault(); nodes.at(-1).focus(); }
        if (!event.shiftKey && document.activeElement === nodes.at(-1)) { event.preventDefault(); nodes[0].focus(); }
    }
});
window.addEventListener('resize', () => library(document.body.classList.contains('library-open')));
for (const id of ['idea','kind']) $(id).addEventListener('input', ideaHelp);
$('copy-file').onclick = async () => {
    try { await navigator.clipboard.writeText($('file-content').textContent); toast('File copied to clipboard.'); }
    catch { toast('Clipboard unavailable. Select the file text and copy it manually.'); }
};
$('preview-frame').addEventListener('load', () => {
    if (!previewSession) return;
    previewReady = true;
});
setInterval(() => {
    if (!previewSession) return;
    const seconds = Math.max(0, Math.ceil((previewExpiresAt - Date.now()) / 1000));
    const timeLeft = `${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;
    $('preview-status').textContent = document.documentElement.lang === 'ar'
        ? !seconds ? 'انتهت المعاينة. افتح معاينة جديدة للمتابعة ببيانات تجريبية جديدة.' : previewReady ? `جلسة مؤقتة · الوقت المتبقي ${timeLeft} · الحد الأقصى ${previewRequestLimit} طلبًا للخادم. إغلاق المعاينة أو فتحها مجددًا يعيد ضبط البيانات التجريبية.` : 'جارٍ تشغيل المعاينة المعزولة…'
        : !seconds ? 'This preview has expired. Open a new preview to continue; demo data resets.' : previewReady ? `Temporary session · ${timeLeft} remaining · maximum ${previewRequestLimit} backend requests. Close or reopen to reset demo data.` : 'Starting the isolated application…';
}, 1000);
async function init() {
    library(false);
    try {
        const meta = await api('/api/meta');
        runtimeProvider = meta.provider;
        runtimeMeta = meta;
        for(const option of profile.options) option.disabled=meta.provider==='mock'&&option.value!=='collection';
        if(meta.provider==='mock')profile.value='collection';
        document.dispatchEvent(new CustomEvent('studio-ready',{detail:meta}));
        ideaHelp();
        $('web-sample').disabled = meta.provider === 'mock';
        document.querySelectorAll('[data-ai-sample]').forEach(button=>{button.disabled=meta.provider==='mock';});
        storeSample.disabled = meta.provider === 'mock';
        $('web-sample').title = meta.provider === 'mock' ? 'StudyBoard requires a real local or cloud model; mock uses its fixed fixture.' : 'Fill the brief without starting any AI request';
        $('build-mode-note').hidden = meta.web_build_mode !== 'guided';
        $('provider-badge').textContent = meta.provider === 'mock' ? 'Deterministic mock' : (meta.provider === 'ollama' ? 'Local · ' : 'Configured · ') + meta.model;
        $('database-badge').textContent = meta.database;
        $('mock-explanation').hidden = meta.provider !== 'mock';
        if (!meta.sandbox_ready) {
            $('system-details').hidden = false;
            $('system-toggle').setAttribute('aria-expanded', 'true');
            $('notice').textContent = meta.sandbox_message;
            $('notice').hidden = false;
        }
        await providerStatus();
        await projects();
        const linked = new URLSearchParams(window.location.search).get('project');
        const saved = linked && /^[a-f0-9-]{36}$/.test(linked) ? linked : localStorage.getItem('agent-team-project');
        if (saved) await openProject(saved);
    } catch (e) {
        error(e.message);
    }
}
setInterval(() => {
    if (current && !busy) refresh().catch(e => error(e.message));
}, 2000);
init();
setInterval(() => { if (!busy) providerStatus(); }, 5000);
