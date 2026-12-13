"""Browser gate over the actual saved native worker answer and PHP journal.

Only the CRM shell/identity is replaced by the loopback fixture. The staged
question renderer, forms, browser event delegate, HTTP POST action, native
PHP session/CSRF and MariaDB journal are real. No production config or IO.
"""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

from playwright.sync_api import expect, sync_playwright


def verify_browser_cards(root, jid, first_id, second_id):
    executable = next((p for name in ('google-chrome', 'google-chrome-stable',
                                     'chromium', 'chromium-browser')
                       if (p := shutil.which(name))), None)
    if not executable:
        raise AssertionError('Chrome/Chromium executable required for browser gate')
    with tempfile.TemporaryDirectory(prefix='hub1-browser-session-') as tmp:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        address = f'http://127.0.0.1:{port}'
        env = dict(os.environ, HUB1_BROWSER_FIXTURE='1',
                   HUB1_BROWSER_FIXTURE_ROOT=str(root), HUB1_BROWSER_FIXTURE_JOB=str(jid))
        router = Path(__file__).with_name('php_cross_review_lifecycle.php')
        log = Path(tmp) / 'php.log'
        with log.open('wb') as stream:
            proc = subprocess.Popen(
                ['php', '-d', f'session.save_path={tmp}', '-d', 'session.use_strict_mode=1',
                 '-S', f'127.0.0.1:{port}', str(router)],
                cwd=tmp, env=env, stdout=stream, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    if proc.poll() is not None:
                        raise AssertionError('PHP browser fixture exited before readiness')
                    try:
                        with socket.create_connection(('127.0.0.1', port), timeout=.2):
                            break
                    except OSError:
                        time.sleep(.05)
                else:
                    raise AssertionError('PHP browser fixture did not become ready')
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=executable, headless=True,
                                                         args=['--no-sandbox'])
                    try:
                        context = browser.new_context(viewport={'width': 1280, 'height': 900},
                                                      service_workers='block')
                        blocked = []
                        errors = []
                        def local_only(route):
                            if route.request.url.startswith(address + '/'):
                                route.continue_()
                            else:
                                blocked.append(route.request.url)
                                route.abort()
                        context.route('**/*', local_only)
                        page = context.new_page()
                        page.on('pageerror', lambda exc: errors.append(str(exc)))
                        response = page.goto(address + '/', wait_until='domcontentloaded')
                        assert response is not None and response.ok
                        cards = page.locator('[data-hub1-project-id]')
                        expect(cards).to_have_count(2)
                        first = page.locator(f'[data-hub1-project-id="{first_id}"]')
                        second = page.locator(f'[data-hub1-project-id="{second_id}"]')

                        def reveal(card):
                            # A real click if the staged history wraps a question in details.
                            for _ in range(6):
                                if card.is_visible():
                                    return
                                closed = card.locator('xpath=ancestor::details[not(@open)]')
                                if not closed.count():
                                    break
                                closed.first.locator(':scope > summary').click()
                            expect(card).to_be_visible()

                        def state(card, revision, label):
                            reveal(card)
                            expect(card.locator('[name="hub1_revision"]')).to_have_value(str(revision))
                            expect(card.locator('[data-hub1-decision-label]')).to_have_text(label)
                            expect(card.locator('[name="hub1_origin"]')).to_have_value('cross_job')
                            expect(card.locator('[name="job_id"]')).to_have_value(str(jid))

                        def token(card):
                            return card.locator('[data-hub1-review-form] [name="felice_agent086_csrf"]').input_value()

                        def action(card, proposal, decision, revision, label):
                            previous = token(card)
                            with page.expect_response(lambda r: r.request.method == 'POST') as pending:
                                card.locator(f'button[name="hub1_decision"][value="{decision}"]').click()
                            result = pending.value
                            assert result.ok, result.text()
                            body = result.json()
                            assert body['schema'] == 'felice.hub1.proposal.review_response.v1', body
                            assert body['ok'] is True and body['proposal_id'] == proposal, body
                            assert body['revision'] == revision and body['status'] == decision, body
                            assert body['external_writes_performed'] is False, body
                            assert body['execution_status'] == 'not_started', body
                            assert all(body[k] is None for k in
                                       ('provider_read_check', 'provider_read', 'provider_execution')), body
                            assert body['csrf'] and body['csrf'] != previous
                            state(card, revision, label)
                            expect(first.locator('[name="felice_agent086_csrf"]')).to_have_value(body['csrf'])
                            expect(second.locator('[name="felice_agent086_csrf"]')).to_have_value(body['csrf'])
                            expect(card.locator('.felice-hub1-project-result')).to_contain_text('сохранен',
                                                                                               ignore_case=True)
                            assert page.evaluate('window.__hub1FixturePage') == 'original-document'

                        state(first, 2, 'Отклонено')
                        state(second, 1, 'Согласовано')
                        assert token(first) == token(second) and token(first)
                        page.evaluate("window.__hub1FixturePage = 'original-document'")
                        action(first, first_id, 'approved_for_preparation', 3, 'Согласовано')
                        expect(first.locator('[data-hub1-approved-state]')).to_be_visible()
                        expect(first.locator('button[value="approved_for_preparation"]')).to_be_hidden()
                        state(second, 1, 'Согласовано')
                        action(second, second_id, 'deferred', 2, 'Отложено')
                        expect(second.locator('[data-hub1-approved-state]')).to_be_hidden()
                        expect(second.locator('button[value="approved_for_preparation"]')).to_be_visible()
                        state(first, 3, 'Согласовано')
                        assert page.reload(wait_until='domcontentloaded').ok
                        state(first, 3, 'Согласовано')
                        state(second, 2, 'Отложено')
                        expect(cards).to_have_count(2)
                        expect(page.locator('[name="agent_action"][value="hub1_direct_execute_confirm"]')).to_have_count(0)
                        expect(page.locator('[name="agent_action"][value="hub1_provider_read_request"]')).to_have_count(0)
                        assert not errors, errors
                        assert not blocked, blocked
                        context.close()
                    finally:
                        browser.close()
            except BaseException:
                stream.flush()
                print(log.read_text(errors='replace')[-10000:])
                raise
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
    print('Chromium native saved cards → real HTTP/CSRF → independent decisions → reload: OK')
