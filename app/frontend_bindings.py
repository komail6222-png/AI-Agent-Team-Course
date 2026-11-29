"""Derive unambiguous form bindings from new HTML and its approved API. No source execution."""
from html.parser import HTMLParser
from html import escape

from app.providers import ProviderError


def form_markup(api):
    """Provide source recipes with real controls bound to the approved route names."""
    forms = []
    for index, endpoint in enumerate(api.endpoints):
        if endpoint.method != 'POST':
            continue
        form_id = f'form{index}'
        status, result = f'status{index}', f'result{index}'
        lines = [
            f'<form id="{form_id}" class="app-stack" data-agent-route="{escape(endpoint.path, quote=True)}" '
            f'data-agent-status="{status}" data-agent-result="{result}">'
        ]
        for field in endpoint.request:
            name = escape(field.name, quote=True)
            identifier = f'{form_id}_{name}'
            required = ' required' if field.required else ''
            lines.extend(['  <div class="app-field">', f'  <label for="{identifier}">{escape(field.name)}</label>'])
            if field.type == 'boolean':
                lines.extend([
                    f'  <select id="{identifier}" name="{name}"{required}>',
                    '    <option value="">Choose</option><option value="true">Yes</option><option value="false">No</option>',
                    '  </select>',
                ])
            else:
                kind = 'number' if field.type in {'number', 'integer'} else 'text'
                limits = ''
                if kind == 'number':
                    limits = ' step="1"' if field.type == 'integer' else ' step="any"'
                    if field.minimum is not None:
                        limits += f' min="{field.minimum}"'
                    if field.maximum is not None:
                        limits += f' max="{field.maximum}"'
                lines.append(f'  <input id="{identifier}" name="{name}" type="{kind}"{limits}{required}>')
            lines.append('  </div>')
        lines.extend([
            f'  <button id="submit{index}" type="submit" class="app-action">Submit</button>',
            f'  <button id="clear{index}" type="reset" class="app-action">Clear</button>',
            f'  <p id="{status}" role="status" aria-live="polite"></p>',
            f'  <output id="{result}" aria-live="polite"></output>',
            '</form>',
        ])
        forms.append({'method': endpoint.method, 'path': endpoint.path, 'source': '\n'.join(lines)})
    return forms


class BindingDocument(HTMLParser):
    def __init__(self, *, new_draft=False):
        super().__init__()
        self.new_draft = new_draft
        self.forms = []
        self.controls = []
        self.ids = set()
        self.statuses = set()
        self.results = set()
        self.regions = set()
        self.current = None
        self.disabled_fieldsets = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if self.new_draft and len(attrs) != len(attributes):
            raise ProviderError('Each HTML attribute may appear only once per element. Remove duplicate attributes before binding forms.')
        if tag == 'fieldset':
            self.disabled_fieldsets.append('disabled' in attrs)
        identifier = attrs.get('id', '')
        if identifier:
            if identifier in self.ids:
                raise ProviderError('HTML IDs must be unique')
            self.ids.add(identifier)
        if tag == 'form':
            if self.current is not None:
                raise ProviderError('Use separate semantic forms, never nested forms')
            self.current = len(self.forms)
            self.forms.append({
                'id': identifier, 'route': attrs.get('data-agent-route'),
                'status': attrs.get('data-agent-status'), 'result': attrs.get('data-agent-result'),
            })
        if tag in {'input', 'select', 'textarea', 'button'}:
            self.controls.append({
                'id': identifier, 'name': attrs.get('name', ''),
                # A valueless or empty type uses the HTML default (button: submit, input: text).
                'type': (attrs.get('type') or ('submit' if tag == 'button' else 'text')).lower(),
                'tag': tag, 'disabled': 'disabled' in attrs or any(self.disabled_fieldsets),
                'form': self.current, 'explicit_form': attrs.get('form'),
                'id_position': self.getpos() if 'id' not in attrs else None,
            })
        if identifier and (attrs.get('role') in {'status', 'alert'} or attrs.get('aria-live') or tag == 'output'):
            self.regions.add(identifier)
            if tag == 'output' or 'data-agent-result' in attrs:
                self.results.add(identifier)
            else:
                self.statuses.add(identifier)

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current = None
        if tag == 'fieldset' and self.disabled_fieldsets:
            self.disabled_fieldsets.pop()


def binding_contract(source, api):
    """Choose only a uniquely matching form and explicit or unique feedback regions."""
    document = BindingDocument()
    document.feed(source)
    actions, _ = _bind_actions(document, api)
    return {
        'version': 'frontend-bindings-v1', 'actions': actions,
        'reset': 'Use native button type=reset. Bound forms clear their status and result on reset; no custom reset listener is needed.',
    }


def prepare_binding_markup(source, api):
    """Give a new draft's uniquely matched submit controls IDs before compiling its bindings."""
    document = BindingDocument(new_draft=True)
    document.feed(source)
    _, additions = _bind_actions(document, api, prepare=True)
    if not additions:
        return source
    lines = source.split('\n')
    for (row, column), tag, identifier in sorted(additions, reverse=True):
        line = lines[row - 1]
        end_of_tag_name = column + 1 + len(tag)
        lines[row - 1] = line[:end_of_tag_name] + f' id="{identifier}"' + line[end_of_tag_name:]
    return '\n'.join(lines)


def _bind_actions(document, api, *, prepare=False):
    actions = []
    additions = []
    for route_index, endpoint in enumerate(api.endpoints):
        if endpoint.method != 'POST':
            continue
        required = {field.name for field in endpoint.request if field.required}
        allowed = {field.name for field in endpoint.request}
        candidates = []
        for index, form in enumerate(document.forms):
            if form['route'] is not None and form['route'] != endpoint.path:
                continue
            controls = [
                control for control in document.controls if not control['disabled']
                and (control['explicit_form'] == form['id'] if control['explicit_form'] is not None
                     else control['form'] == index)
            ]
            names = {control['name'] for control in controls
                     if control['tag'] != 'button' and control['type'] not in {'submit', 'reset', 'button'}
                     and control['name']}
            submits = [control for control in controls
                       if control['tag'] in {'input', 'button'} and control['type'] == 'submit']
            if required <= names <= allowed and form['id'] and len(submits) == 1 and (prepare or submits[0]['id']):
                if any(control['id'] in {'reportValidity', 'setAttribute', 'getAttribute', 'addEventListener', 'removeEventListener'}
                       or control['name'] in {'reportValidity', 'setAttribute', 'getAttribute', 'addEventListener', 'removeEventListener'}
                       for control in controls):
                    raise ProviderError('Rename form controls that shadow native browser form methods')
                if any(control['id'] in {'reset', 'resetBtn', 'resetButton'} and control['type'] != 'reset'
                       for control in controls):
                    raise ProviderError('Use a native type=reset button for reset controls so compiled reset handling can clear feedback')
                candidates.append((form, submits[0]))
        if len(candidates) != 1:
            raise ProviderError('Each POST route needs one uniquely matching form with an id attribute, controls whose name attributes are exactly the approved request names, and one submit button with an id attribute; use data-agent-route for ambiguous forms')
        form, submit = candidates[0]
        status = form['status'] or (next(iter(document.statuses)) if len(document.statuses) == 1 else None)
        result = form['result'] or (next(iter(document.results)) if len(document.results) == 1 else None)
        if status not in document.regions or result not in document.regions or status == result:
            raise ProviderError('Give each form distinct accessible status/result IDs; use data-agent-status and data-agent-result when feedback regions are ambiguous')
        button = submit['id']
        if not button:
            if submit['id_position'] is None:
                raise ProviderError('Give the submit control one non-empty id attribute')
            base_id = f'agent-submit-{route_index}'
            button = base_id
            suffix = 0
            while button in document.ids:
                suffix += 1
                button = f'{base_id}-{suffix}'
            document.ids.add(button)
            additions.append((submit['id_position'], submit['tag'], button))
        actions.append({
            'function': f'bindAction{route_index}', 'request_function': f'requestRoute{route_index}',
            'method': endpoint.method, 'path': endpoint.path, 'form': form['id'],
            'button': button, 'status': status, 'result': result,
            'request_names': [field.name for field in endpoint.request],
            'response_names': [field.name for field in endpoint.response],
        })
    if len({action['form'] for action in actions}) != len(actions):
        raise ProviderError('Use a separate named form for each POST route')
    return actions, additions
