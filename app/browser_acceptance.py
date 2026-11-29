"""Trusted Chromium scenarios for reviewed local previews."""

from urllib.parse import urlsplit

from app.custom_api import MARKER, approved_api
from app.browser_plan import create_list_check
from app.preview_gateway import ORIGIN


def scenario(plan):
    if not plan or MARKER not in plan.get('design', ''):
        return None
    api = approved_api(plan)
    if create_list_check(plan['design'].split(MARKER)[0], api):
        return 'create_list'
    routes = {(route.method, route.path): {field.name for field in route.request}
              for route in api.endpoints}
    if (routes.get(('POST', '/api/add_task')) == {'task_name'}
            and routes.get(('GET', '/api/tasks')) == set()):
        return 'tasks'
    if (routes == {('POST', '/api/book'): {'name', 'time'}}
            and 'Quality conflict key: POST /api/book time' in plan['design'].split(MARKER)[0].splitlines()):
        return 'booking'
    return None


def run(url, mode, planned=None):
    from playwright.sync_api import Error, TimeoutError, expect, sync_playwright

    address = urlsplit(url)
    if f'{address.scheme}://{address.netloc}' != ORIGIN or not address.path.endswith('/view/'):
        raise ValueError('Browser checks require an isolated preview session')
    descriptor, success_status = planned or (None, 200 if mode == 'booking' else 201)
    path = descriptor.route if descriptor else '/api/book' if mode == 'booking' else '/api/add_task'
    name_field = descriptor.field if descriptor else 'name' if mode == 'booking' else 'task_name'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            context = browser.new_context(service_workers='block')
            context.route('**/*', lambda route: route.continue_()
                          if route.request.url.startswith(url) else route.abort())
            page = context.new_page()
            page.set_default_timeout(3000)
            page.goto(url, timeout=8000)
            form = page.locator(f'form[data-agent-route="{path}"]')
            field = form.locator(f'[name="{name_field}"]')
            submit = form.locator('button[type="submit"],input[type="submit"]')
            feedback = form.locator('[aria-live][role="status"],[aria-live][role="alert"]')
            posts = []
            navigations = []
            page.on('request', lambda request: posts.append(request.url) if request.method == 'POST' else None)
            page.on('framenavigated', lambda frame: navigations.append(frame.url) if frame == page.main_frame else None)

            def post(status):
                with page.expect_response(lambda response: response.request.method == 'POST'
                                          and response.url == url + path.lstrip('/')) as result:
                    submit.click()
                assert result.value.status == status

            check = 'layout'
            try:
                expect(field).to_be_visible(timeout=3000)
                if descriptor:
                    listing = page.locator('[data-acceptance-list]')
                    expect(listing).to_be_attached(timeout=3000)
                if mode == 'booking':
                    slot = form.locator('select[name="time"]')
                    expect(slot).to_be_visible(timeout=3000)
                    assert slot.locator('option[value]:not([value=""])').evaluate_all(
                        '(options) => options.map(option => option.value)') == ['09:00', '10:00', '11:00']
                    slot.select_option('09:00')
                check = 'save'
                name = descriptor.sample if descriptor else 'مراجعة المشروع'
                if descriptor:
                    # A sample already rendered in the list cannot prove that save updated it.
                    check = 'appearance'
                    assert not listing.get_by_text(name, exact=False).count()
                    check = 'save'
                field.fill(name)
                post(success_status)
                check = 'appearance'
                if mode == 'booking':
                    listing = page.locator('[data-booking-availability]')
                    expect(listing.get_by_text('09:00', exact=False)).to_contain_text('محجوزة', timeout=3000)
                elif descriptor:
                    expect(listing).to_contain_text(name, timeout=3000)
                    expect(listing).to_be_visible(timeout=3000)
                else:
                    listing = page.get_by_role('list').filter(has_text=name)
                    expect(listing).to_be_visible(timeout=3000)
                assert not navigations
                saved = listing.inner_text()
                check = 'rejection'
                if mode == 'booking':
                    field.fill('طلب مكرر')
                    slot.select_option('09:00')
                    post(409)
                    expect(feedback).to_contain_text('هذه الفترة محجوزة', timeout=3000)
                else:
                    count = len(posts)
                    for blank in ('', '   '):
                        field.fill(blank)
                        submit.click()
                        assert feedback.inner_text() == (descriptor.blank_message if descriptor else 'أدخل اسم المهمة.')
                    assert len(posts) == count
                expect(feedback).to_have_attribute('role', 'alert', timeout=3000)
                check = 'preservation'
                expect(listing).to_have_text(saved, use_inner_text=True, timeout=3000)
                assert not navigations
            except (AssertionError, TimeoutError):
                return 'failed', check
            except Error:
                if page.is_closed():
                    raise
                return 'failed', check
            return 'passed', 'all'
        finally:
            browser.close()
