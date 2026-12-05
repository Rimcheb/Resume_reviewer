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


class Browser:
    def __init__(self, base):
        self.base = base
        self.client = build_opener(HTTPCookieProcessor(CookieJar()))

    def get(self, path):
        with self.client.open(self.base + path, timeout=20) as response:
            return response.read().decode()

    def post(self, page, path, **fields):
        token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', self.get(page))[1]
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
    browsers = [Browser(base), Browser(base)]
    assert json.loads(browsers[0].get('/health'))['status'] == 'ok'
    assert json.loads(browsers[0].get('/ready'))['status'] == 'ready'
    for role, browser in zip(('writer', 'reviewer'), browsers):
        credentials = dict(email=f'service-test-{role}-{state["tag"]}@example.com', password=state['password'])
        if args.mode == 'create':
            assert browser.post('/register', '/register', display_name='Test ' + role.title(), **credentials)[0] == '/login'
        assert browser.post('/login', '/login', **credentials)[0] == '/resumes'
    owner, peer = browsers
    resume = 'Fictional service test ' + state['tag'] + ': built a scheduling tool for classmates.'
    comment = 'Explain your own contribution and what you learned.'
    if args.mode == 'create':
        path, body = owner.post('/resumes/new', '/resumes', resume=resume,
                                target_field='Software engineering', feedback_request='Check clarity.')
        assert re.fullmatch(r'/resumes/\d+', path) and resume in body
        state['path'] = path
        args.state.write_text(json.dumps(state))
        # Start the real review timer before measuring the five-minute minimum.
        review_page = peer.get(path)
        minimum = int(re.search(r'id="review-timer"[^>]*data-min="(\d+)"', review_page)[1])
        print(f'Waiting {minimum} seconds for the review timer.', flush=True)
        time.sleep(minimum + 1)
        assert comment in peer.post(path, path + '/comments', line='1', clarity=comment, formatting='Use clear headings.',
                                    role_fit='Name the role.', top_changes='Lead with a project.')[1]
        body = owner.get(path)
        rating_path = re.search(r'action="(/comments/\d+/rating)"', body)[1]
        state['rating_path'] = rating_path
        args.state.write_text(json.dumps(state))
        assert 'Owner rated this helpful' in owner.post(path, rating_path, helpful='1')[1]
        for method in ('edit', 'delete'):
            try:
                if method == 'edit':
                    peer.get(path + '/edit')
                else:
                    peer.post(path, path + '/delete')
            except HTTPError as error:
                assert error.code == 403
                error.close()
            else:
                raise AssertionError('Another user can change the owner resume')
        try:
            owner.client.open(Request(base + path + '/comments', urlencode({'comment': 'No token'}).encode()), timeout=20)
        except HTTPError as error:
            assert error.code == 400
            error.close()
        else:
            raise AssertionError('Missing CSRF token accepted')
    for browser in browsers:
        body = browser.get(state['path'])
        assert resume in body and comment in body and 'Owner rated this helpful' in body
        assert 'Test Reviewer' in body
        assert 'app-header' in body and 'review-grid' in body
    assert 'class="badge">Your résumé' in owner.get('/my-resumes')
    assert 'Your résumé' not in peer.get('/my-resumes')
    assert state['path'] in owner.get('/resumes?field=Software+engineering')
    print(args.mode + ': health/readiness, both logins, blue UI, resume, peer feedback and rating passed.')
    print('Discussion:', base + state['path'])
    print('Private test state:', args.state)


if __name__ == '__main__':
    main()
