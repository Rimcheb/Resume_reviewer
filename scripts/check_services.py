"""Exercise the local services with two fictional accounts and retained test data."""

import argparse
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, Request


def require(condition, message):
    """Stop at the first failed smoke check and say what was expected."""
    if not condition:
        raise SystemExit(f"Service check failed. {message}")


def page_value(html, pattern, description):
    """Find a value in the rendered app page or report what was missing."""
    match = re.search(pattern, html)
    require(match is not None, f"Could not find {description}.")
    return match.group(1)


class Browser:
    def __init__(self, base):
        self.base = base
        self.client = build_opener(HTTPCookieProcessor(CookieJar()))

    def get(self, path):
        with self.client.open(self.base + path, timeout=20) as response:
            return response.read().decode()

    def post(self, page, path, **fields):
        token = page_value(self.get(page), r'name="csrf_token"[^>]*value="([^"]+)"',
                           f"the CSRF token on {page}")
        body = urlencode({**fields, 'csrf_token': token}).encode()
        with self.client.open(Request(self.base + path, body), timeout=20) as response:
            return urlsplit(response.url).path, response.read().decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('create', 'verify'))
    parser.add_argument('--url', default='http://localhost:5001')
    parser.add_argument('--state', type=Path, required=True,
                        help='Private local JSON file holding fictional test credentials')
    args = parser.parse_args()
    base = args.url.rstrip('/')
    address = urlsplit(base)
    if address.hostname not in ('localhost', '127.0.0.1', '::1') or address.scheme != 'http':
        parser.error('Use the local Docker URL; this script is not for public deployments.')
    if args.mode == 'create':
        state = {'tag': secrets.token_hex(5), 'password': secrets.token_urlsafe(24)}
        args.state.touch(mode=0o600, exist_ok=False)
        args.state.write_text(json.dumps(state))
    else:
        state = json.loads(args.state.read_text())
    owner = Browser(base)
    peer = Browser(base)
    browsers = (('writer', owner), ('reviewer', peer))
    for path, expected_status in (('/health', 'ok'), ('/ready', 'ready')):
        try:
            status = json.loads(owner.get(path)).get('status')
        except HTTPError as error:
            status_code = error.code
            error.close()
            raise SystemExit(f"Service check failed. {path} returned HTTP {status_code}. Expected HTTP 200.") from None
        require(status == expected_status, f"{path} returned {status!r}. Expected {expected_status!r}.")
    for role, browser in browsers:
        credentials = dict(email=f'service-test-{role}-{state["tag"]}@example.com', password=state['password'])
        if args.mode == 'create':
            registration_path, _ = browser.post('/register', '/register',
                                                display_name='Test ' + role.title(), **credentials)
            require(registration_path == '/login', f"The {role}'s registration did not reach the login page.")
        login_path, _ = browser.post('/login', '/login', **credentials)
        require(login_path == '/resumes', f"The {role}'s login did not open the résumé feed.")
    resume = 'Fictional service test ' + state['tag'] + ': built a scheduling tool for classmates.'
    comment = 'Explain your own contribution and what you learned.'
    if args.mode == 'create':
        path, body = owner.post('/resumes/new', '/resumes', resume=resume,
                                target_field='Software engineering', feedback_request='Check clarity.')
        require(re.fullmatch(r'/resumes/\d+', path) and resume in body,
                "The writer's submission did not open its saved résumé.")
        state['path'] = path
        args.state.write_text(json.dumps(state))
        # Start the real review timer before measuring the five-minute minimum.
        review_page = peer.get(path)
        minimum = int(page_value(review_page, r'id="review-timer"[^>]*data-min="(\d+)"',
                                 "the peer review timer"))
        print(f'Waiting {minimum} seconds for the review timer.', flush=True)
        time.sleep(minimum + 1)
        _, discussion = peer.post(path, path + '/comments', line='1', clarity=comment,
                                  formatting='Use clear headings.', role_fit='Name the role.',
                                  top_changes='Lead with a project.')
        require(comment in discussion, "The review was missing after posting it.")
        body = owner.get(path)
        rating_path = page_value(body, r'action="(/comments/\d+/rating)"', "the owner's rating form")
        state['rating_path'] = rating_path
        args.state.write_text(json.dumps(state))
        _, rated_discussion = owner.post(path, rating_path, helpful='1')
        require('Owner rated this helpful' in rated_discussion, "The helpful rating was missing after saving it.")
        for action in ('edit', 'delete'):
            try:
                if action == 'edit':
                    peer.get(path + '/edit')
                else:
                    peer.post(path, path + '/delete')
            except HTTPError as error:
                status = error.code
                error.close()
                require(status == 403, f"The reviewer's {action} request returned HTTP {status}. Expected HTTP 403.")
            else:
                raise SystemExit(f"Service check failed. The reviewer's {action} request should return HTTP 403.")
        try:
            request = Request(base + path + '/comments', urlencode({'comment': 'No token'}).encode())
            with owner.client.open(request, timeout=20) as response:
                status = response.status
        except HTTPError as error:
            status = error.code
            error.close()
        require(status == 400, f"The request without a CSRF token returned HTTP {status}. Expected HTTP 400.")

    require('path' in state, "The state file has no saved discussion. Run create before verify.")
    for role, browser in browsers:
        body = browser.get(state['path'])
        require(resume in body and comment in body and 'Owner rated this helpful' in body,
                f"The {role}'s discussion was missing the saved résumé, review, or rating.")
        require('Test Reviewer' in body, f"The {role}'s discussion did not show the reviewer's name.")
        require('app-header' in body and 'review-grid' in body, f"The {role}'s discussion layout was missing.")
    require('class="badge">Your résumé' in owner.get('/my-resumes'), "The writer's résumé was missing from My Résumés.")
    require('Your résumé' not in peer.get('/my-resumes'), "The reviewer saw an unexpected résumé in My Résumés.")
    require(state['path'] in owner.get('/resumes?field=Software+engineering'),
            "The saved résumé was missing from the Software engineering feed.")
    print(args.mode + ': health/readiness, both logins, page layout, resume, peer feedback and rating passed.')
    print('Discussion:', base + state['path'])
    print('Private test state:', args.state)


if __name__ == '__main__':
    main()
