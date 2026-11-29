"""Reviewed, optional client components. No source injection, downloads or additional agent identities."""
from hashlib import sha256

VERSION = 'mobile-ui-v1'
STYLE = '''/* Adapt colors/type to the approved design; these primitives are mobile-first. */
*,*::before,*::after{box-sizing:border-box}
.app-shell{max-inline-size:72rem;margin-inline:auto;padding:clamp(1rem,4vw,2rem);padding-bottom:max(1rem,env(safe-area-inset-bottom))}
.app-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:1rem}
.app-stack{display:grid;gap:1rem;min-inline-size:0}
.app-field{display:grid;gap:.4rem;min-inline-size:0}
.app-field input,.app-field select,.app-field textarea{inline-size:100%;min-block-size:44px;font:inherit;padding:.65rem}
.app-action{min-inline-size:44px;min-block-size:44px;font:inherit;padding:.65rem 1rem;cursor:pointer}
.app-action:disabled{cursor:wait;opacity:.65}
:focus-visible{outline:3px solid currentColor;outline-offset:3px}
@media(prefers-reduced-motion:reduce){.app-action{transition:none;animation:none}}
'''
FORM = '''function bindAsyncForm(form, button, status, action, renderResult, messages = {}) {
  let pending = false;
  const submit = async (event) => {
    event.preventDefault();
    if (pending || button.disabled || !form.reportValidity()) return;
    pending = true;
    button.disabled = true;
    form.setAttribute('aria-busy', 'true');
    status.setAttribute('role', 'status');
    status.textContent = messages.pending || 'Working…';
    try {
      const data = await action(new FormData(form));
      await renderResult(data);
      status.textContent = messages.success || 'Done.';
    } catch (error) {
      status.setAttribute('role', 'alert');
      status.textContent = error instanceof Error ? error.message : (messages.error || 'Unable to complete the action.');
    } finally {
      pending = false;
      button.disabled = false;
      form.setAttribute('aria-busy', 'false');
    }
  };
  form.addEventListener('submit', submit);
  return () => form.removeEventListener('submit', submit);
}'''


def components(path):
    sources = {'mobile_layout':STYLE} if path in {'static/index.html','static/style.css'} else {'async_form':FORM}
    return {'version':VERSION,'sources':sources,
        'sha256':{key:sha256(source.encode()).hexdigest() for key,source in sources.items()},
        'usage':'Optional reviewed components: adapt to approved copy/style and DOM IDs. With request recipes, use Object.fromEntries(formData). '
            'Render results only on success; keep inputs/results after failure. PWA delivery still requires a reviewed manifest, secure serving and device testing.'}
