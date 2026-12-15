"""Check that the internal API enforces its own validation and permissions."""

import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import database
from backend.review_rules import review_content
from backend.feedback_api import create_app


class FeedbackAPITests(unittest.TestCase):
    def setUp(self):
        """Build an isolated feedback API and seed the users needed for authorization tests."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app({'TESTING': True, 'DATABASE_URL': None,
                               'DATABASE': str(Path(folder.name) / 'api.sqlite'),
                               'FEEDBACK_API_KEY': 'test-internal-key'})
        self.addCleanup(self.app.extensions['database_engine'].dispose)
        self.assertEqual(self.app.test_cli_runner().invoke(args=['init-db']).exit_code, 0)
        with self.app.app_context():
            self.owner = database.create_user('private-owner@example.com', 'private-hash', 'Alex')
            self.peer = database.create_user('private-peer@example.com', 'private-hash', 'Sam')
        self.client = self.app.test_client()
        self.fields = dict(content='Built a scheduling tool.', target_field='Software engineering', feedback_request='Check clarity.')

    def call(self, method, path, data=None, user=None):
        """Send a JSON request with the test service key and selected user's ID."""
        return self.client.open(path, method=method, json=data, headers={
            'Authorization': 'Bearer test-internal-key',
            'X-User-ID': str((user or self.owner)['id']),
        })

    def resume(self):
        """Create the fixture résumé through the API and check its resource location."""
        result = self.call('POST', '/api/resumes', self.fields)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.location, f'/api/resumes/{result.json["id"]}')
        return result.json

    def review_text(self, clarity='Explain the outcome.'):
        """Build a valid four-section review with an optional custom clarity answer."""
        content, error = review_content(dict(
            clarity=clarity, formatting='Use headings.',
            role_fit='Name the role.', top_changes='Show a project.',
        ))
        self.assertIsNone(error)
        return content

    def test_authentication_required_even_with_a_forged_user_header(self):
        """Reject a direct API request that supplies an identity without service authentication."""
        self.assertEqual(self.client.get('/health').status_code, 200)
        self.assertEqual(self.client.get('/ready').status_code, 200)
        for headers in ({}, {'X-User-ID': str(self.owner['id'])},
                        {'Authorization': 'Bearer wrong', 'X-User-ID': str(self.owner['id'])},
                        {'Authorization': 'Bearer test-internal-key', 'X-User-ID': '99999'},
                        {'Authorization': 'Bearer test-internal-key', 'X-User-ID': 'not-a-number'}):
            result = self.client.get('/api/resumes', headers=headers)
            self.assertEqual(result.status_code, 401)
            self.assertEqual(result.headers['WWW-Authenticate'], 'Bearer realm="feedback"')
            self.assertEqual(result.json, {'error': 'Unauthorized'})

    def test_method_not_allowed_returns_json_and_allow_header(self):
        """Check that an unsupported method returns JSON and preserves the Allow header."""
        result = self.call('PUT', '/api/resumes')
        self.assertEqual(result.status_code, 405)
        self.assertEqual(result.json, {'error': 'Method Not Allowed'})
        self.assertEqual(set(result.headers['Allow'].split(', ')), {'GET', 'HEAD', 'OPTIONS', 'POST'})

    def test_service_readiness_checks_key_without_a_user_session(self):
        """Accept a valid service key on readiness without requiring a user session."""
        for key, expected in (('wrong', 401), ('test-internal-key', 200)):
            with self.subTest(key=key):
                response = self.client.get('/ready', headers={'Authorization': f'Bearer {key}'})
                self.assertEqual(response.status_code, expected)

    def test_private_formatted_resume_preserves_format_and_audience_on_edit(self):
        """Confirm editing a formatted private résumé preserves its content format and audience."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        fields = dict(self.fields, content='<p>Original</p>', content_format='html')
        created = self.call('POST', '/api/resumes', dict(fields, share_token='private-link'))
        self.assertEqual(created.status_code, 201)
        path = f'/api/resumes/{created.json["id"]}'
        edited = self.call('PATCH', path, dict(fields, content='<p>Updated</p>'))
        self.assertEqual(edited.status_code, 200)
        saved = self.call('GET', path).json
        self.assertEqual(saved['content'], '<p>Updated</p>')
        self.assertEqual(saved['content_format'], 'html')
        self.assertEqual(saved['share_token'], 'private-link')

    def test_resume_permissions_validation_and_pagination(self):
        """Exercise permission checks, input validation, and paging in the résumé API."""
        record = self.resume()
        path = f'/api/resumes/{record["id"]}'
        self.assertEqual(record['user_id'], self.owner['id'])
        self.assertEqual(self.call('GET', path, user=self.peer).status_code, 200)
        for method in ('PATCH', 'DELETE'):
            self.assertEqual(self.call(method, path, self.fields if method == 'PATCH' else None,
                                       self.peer).status_code, 403)
        for fields in ({**self.fields, 'user_id': self.peer['id']},
                       {**self.fields, 'content': 1}, {**self.fields, 'target_field': 'SWE'},
                       {**self.fields, 'content': ' '}, {**self.fields, 'content': 'x' * 20001}):
            self.assertEqual(self.call('POST', '/api/resumes', fields).status_code, 400)
        for query in ('limit=10000', 'offset=-1', 'limit=x', 'field=SWE', 'mine=bad'):
            self.assertEqual(self.call('GET', '/api/resumes?' + query).status_code, 400)
        self.assertEqual(self.call('GET', '/api/resumes?mine=1', user=self.peer).json, [])
        self.assertEqual(len(self.call('GET', '/api/resumes?mine=1').json), 1)
        self.assertEqual(self.call('PATCH', path, {**self.fields, 'content': 'Updated text'}).status_code, 200)
        self.assertEqual(self.call('GET', path).json['content'], 'Updated text')

    def test_head_returns_get_status_and_type_without_a_body(self):
        """Check that HEAD matches GET status and content type on feedback reads."""
        resume = self.resume()
        path = f'/api/resumes/{resume["id"]}'
        comment = self.call('POST', path + '/comments', {'content': 'My follow-up'}).json
        for url in (path, path + '/comments', f'/api/comments/{comment["id"]}'):
            with self.subTest(url=url):
                get = self.call('GET', url, user=self.peer)
                head = self.call('HEAD', url, user=self.peer)
                self.assertEqual(get.status_code, 200)
                self.assertEqual(head.status_code, get.status_code)
                self.assertEqual(head.content_type, get.content_type)
                self.assertEqual(head.data, b'')

    def test_only_the_owner_can_replace_a_private_link(self):
        """Check that only the résumé owner can rotate its share link."""
        resume = self.resume()
        path = f'/api/resumes/{resume["id"]}'
        self.assertFalse(self.call('POST', path + '/share-link').json['changed'])
        self.call('PATCH', path, {**self.fields, 'share_token': 'original'})
        denied = self.call('POST', path + '/share-link', user=self.peer)
        self.assertEqual(denied.status_code, 404)
        self.assertTrue(self.call('POST', path + '/share-link').json['changed'])
        updated = self.call('GET', path).json
        self.assertTrue(updated['share_token'])
        self.assertNotEqual(updated['share_token'], 'original')
        self.assertEqual(updated['content'], resume['content'])

    def test_comments_ratings_names_and_deletion(self):
        """Exercise discussion and rating changes and confirm the API returns public names."""
        resume = self.resume()
        path = f'/api/resumes/{resume["id"]}'
        content = self.review_text()
        review = {'content': content, 'line_number': 1, 'line_text': resume['content']}
        comments_path = path + '/comments'
        for draft, user in (({'content': ''}, self.owner), ({**review, 'content': 'Missing sections'}, self.peer),
                            ({**review, 'line_text': 'Old line'}, self.peer)):
            rejected = self.call('POST', comments_path, draft, user)
            self.assertEqual((rejected.status_code, rejected.json), (400, {'error': 'Bad Request'}))
            self.assertNotIn('Location', rejected.headers)
        for started in (None, int(time.time()) - 60):
            with patch('backend.feedback_api.database.get_review_start', return_value=started):
                early = self.call('POST', comments_path, review, self.peer)
            self.assertEqual(early.status_code, 400)
            self.assertEqual(early.json['code'], 'review_timer_not_ready')
            self.assertNotIn('Location', early.headers)
        with self.app.app_context():
            database.start_review(resume['id'], self.peer['id'], int(time.time()) - 325)
        result = self.call('POST', path + '/comments', review, self.peer)
        self.assertEqual(result.status_code, 201)
        comment = result.json
        self.assertEqual((comment["line_number"], comment["line_text"]), (1, resume["content"]))
        cp = f'/api/comments/{comment["id"]}'
        self.assertEqual(result.location, cp)
        self.assertEqual(self.call('PATCH', cp, {'content': 'Changed by owner'}).status_code, 403)
        self.assertEqual(self.call('DELETE', cp).status_code, 403)
        self.assertEqual(self.call('PUT', cp + '/rating', {'helpful': 1}, self.peer).status_code, 403)
        self.assertEqual(self.call('PUT', cp + '/rating', {'helpful': True}).status_code, 400)
        self.assertEqual(self.call('PUT', cp + '/rating', {'helpful': 1}).status_code, 200)
        self.assertGreaterEqual(comment['review_seconds'], 300)
        self.assertEqual(self.call('PUT', cp + '/specificity', {'specific': 1}).status_code, 200)
        self.assertEqual(self.call('PUT', cp + '/applied', {'applied': 1}).status_code, 200)
        self.assertEqual(self.call('GET', path + '/ratings').json, {str(comment['id']): {'helpful': 1, 'specific': 1}})
        before = self.call('GET', f'/api/reviewers/{self.peer["id"]}').json
        self.assertEqual((before['total'], before['specific_total'], before['applied']), (1, 1, 1))
        self.assertEqual(self.call('PUT', cp + '/exaggeration', {'flagged': 1}).status_code, 200)
        self.assertEqual(self.call('PATCH', cp, {'content': content.replace('Explain the outcome.', 'Clarify your contribution.')}, self.peer).status_code, 200)
        records = self.call('GET', path + '/comments').json
        self.assertEqual(records[0]['author_display_name'], 'Sam')
        self.assertEqual(records[0]['pushes_exaggeration'], 1)
        self.assertNotIn('email', records[0])
        self.assertNotIn('password_hash', records[0])
        reputation = self.call('GET', f'/api/reviewers/{self.peer["id"]}').json
        self.assertEqual((reputation['total'], reputation['specific_total'], reputation['applied']), (0, 0, 0))
        self.assertEqual(self.call('DELETE', cp + '/rating').status_code, 200)
        self.assertEqual(self.call('GET', path + '/ratings').json, {})
        self.assertEqual(self.call('DELETE', cp, user=self.peer).status_code, 200)
        self.assertEqual(self.call('GET', path + '/comments').json, [])
        self.assertEqual(self.call('DELETE', path).status_code, 200)
        self.assertEqual(self.call('GET', path).status_code, 404)

    def test_review_creation_checks_section_limits_before_spending_timer(self):
        """Reject invalid section content before saving the review or spending its timer."""
        resume = self.resume()
        resume_id, peer_id = resume['id'], self.peer['id']
        path = f'/api/resumes/{resume_id}/comments'
        answer = 'x' * 1200
        content = self.review_text(answer)
        review = {'content': content, 'line_number': 1, 'line_text': resume['content']}
        invalid_content = (
            content.replace(answer, answer + 'x', 1),
            content.replace(answer, 'Look here.\n Formatting: \nAdd context.', 1),
        )
        started = int(time.time()) - 325
        with self.app.app_context():
            database.start_review(resume_id, peer_id, started)

        for invalid in invalid_content:
            result = self.call('POST', path, {**review, 'content': invalid}, self.peer)
            self.assertEqual((result.status_code, result.json), (400, {'error': 'Bad Request'}))
            self.assertEqual(self.call('GET', path, user=self.peer).json, [])
            with self.app.app_context():
                self.assertEqual(database.get_review_start(resume_id, peer_id), started)

        accepted = self.call('POST', path, review, self.peer)
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(accepted.json['content'], content)
        with self.app.app_context():
            self.assertIsNone(database.get_review_start(resume_id, peer_id))

    def test_review_uses_the_saved_start_and_accepts_exactly_five_minutes(self):
        """Require a stored timer and accept the review at the five-minute boundary."""
        resume = self.resume()
        resume_id, peer_id = resume['id'], self.peer['id']
        path = f'/api/resumes/{resume_id}/comments'
        review = {'content': self.review_text(), 'line_number': 1, 'line_text': resume['content']}
        started_at = 1_700_000_000

        with patch('backend.feedback_api.time') as clock:
            clock.time.return_value = started_at + 299
            self.assertEqual(self.call('POST', path, review, self.peer).status_code, 400)
            with self.app.app_context():
                database.start_review(resume_id, peer_id, started_at)
            self.assertEqual(self.call('POST', path, review, self.peer).status_code, 400)
            self.assertEqual(self.call('GET', path, user=self.peer).json, [])
            with self.app.app_context():
                self.assertEqual(database.get_review_start(resume_id, peer_id), started_at)

            clock.time.return_value = started_at + 300
            response = self.call('POST', path, review, self.peer)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json['review_seconds'], 300)
            with self.app.app_context():
                self.assertIsNone(database.get_review_start(resume_id, peer_id))

    def test_review_edit_checks_section_limits_without_reclassifying_saved_review(self):
        """Validate answers on edit while keeping the saved review in its original format."""
        resume = self.resume()
        answer = 'x' * 1200
        content = self.review_text(answer)
        legacy_content = content.replace(answer, 'z' * 1201, 1)
        with self.app.app_context():
            comment = database.create_comment(resume['id'], self.peer['id'], legacy_content)
        path = f'/api/comments/{comment["id"]}'

        invalid_content = (
            content.replace(answer, answer + 'x', 1),
            content.replace(answer, 'Look here.\n Formatting: \nAdd context.', 1),
            'A plain-text edit would change the saved review format.',
        )
        for invalid in invalid_content:
            result = self.call('PATCH', path, {'content': invalid}, self.peer)
            self.assertEqual(result.status_code, 400)
            self.assertEqual(self.call('GET', path).json['content'], legacy_content)

        accepted = self.call('PATCH', path, {'content': content}, self.peer)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(self.call('GET', path).json['content'], content)

    def test_legacy_plain_text_peer_comment_remains_editable(self):
        """Keep legacy peer comments editable under the free-text rules."""
        resume = self.resume()
        with self.app.app_context():
            comment = database.create_comment(resume['id'], self.peer['id'], 'Legacy peer feedback.')
        path = f'/api/comments/{comment["id"]}'
        content = 'x' * 1201
        result = self.call('PATCH', path, {'content': content}, self.peer)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.call('GET', path).json['content'], content)

    def test_review_shaped_replies_keep_the_original_rich_text_revision_on_edit(self):
        """Keep replies attached to their original formatted revision even when their text looks like a review."""
        self.app.config['RICH_TEXT_ENABLED'] = True
        fields = dict(self.fields, content='<h2>Projects</h2><p><strong>Built</strong> a scheduler.</p>',
                      content_format='html')
        created = self.call('POST', '/api/resumes', fields)
        self.assertEqual(created.status_code, 201)
        resume_id = created.json['id']
        resume_path = f'/api/resumes/{resume_id}'
        comments_path = resume_path + '/comments'
        with self.app.app_context():
            original = database.get_current_revision(resume_id)['id']
        parent = self.call('POST', comments_path, {'content': 'Original note.', 'revision_id': original})
        self.assertEqual(parent.status_code, 201)

        changed = self.call('PATCH', resume_path, dict(fields, content='<p>A different résumé.</p>'))
        self.assertEqual(changed.status_code, 200)
        with self.app.app_context():
            current = database.get_current_revision(resume_id)['id']
        self.assertNotEqual(current, original)
        parent_id = parent.json['id']
        for author in (self.owner, self.peer):
            with self.subTest(author=author['id']):
                reply = self.call('POST', comments_path, {
                    'content': self.review_text(), 'parent_id': parent_id, 'revision_id': current,
                    'line_number': 2, 'line_text': 'Built a scheduler.',
                }, author)
                self.assertEqual(reply.status_code, 201)
                self.assertIsNone(reply.json['review_seconds'])
                path = f'/api/comments/{reply.json["id"]}'
                edited = self.call('PATCH', path, {'content': 'A short clarification.'}, author)
                self.assertEqual(edited.status_code, 200)
                saved = self.call('GET', path, user=author).json
                self.assertEqual(saved['content'], 'A short clarification.')
                self.assertEqual((saved['parent_id'], saved['revision_id']), (parent_id, original))
                self.assertEqual((saved['line_number'], saved['line_text']), (2, 'Built a scheduler.'))

    def test_owner_followup_with_review_headings_can_be_edited_as_free_text(self):
        """Allow an owner to replace a follow-up with plain text even if it previously had review headings."""
        resume = self.resume()
        content = self.review_text()
        created = self.call('POST', f'/api/resumes/{resume["id"]}/comments', {'content': content})
        self.assertEqual(created.status_code, 201)
        path = f'/api/comments/{created.json["id"]}'
        edited = self.call('PATCH', path, {'content': 'A shorter follow-up.'})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(self.call('GET', path).json['content'], 'A shorter follow-up.')

    def test_reply_quotes_parent_revision_and_leaves_peer_timer_for_a_review(self):
        """Keep the parent's revision on replies and spend the timer only on a valid review."""
        resume = self.resume()
        resume_id = resume['id']
        peer_id = self.peer['id']
        path = f'/api/resumes/{resume_id}/comments'
        with self.app.app_context():
            viewed = database.get_current_revision(resume_id)['id']
            parent = database.create_comment(resume_id, self.owner['id'], 'Original comment', revision_id=viewed)
            database.update_resume(resume_id, 'New text', 'Research', '')
            current = database.get_current_revision(resume_id)['id']
            started = database.start_review(resume_id, peer_id, int(time.time()) - 360)

        old_line = {'line_number': 1, 'line_text': resume['content']}
        reply = self.call('POST', path, {
            'content': 'A reply', 'parent_id': parent['id'], 'revision_id': current, **old_line,
        }, self.peer)
        self.assertEqual(reply.status_code, 201)
        self.assertEqual(reply.json['parent_id'], parent['id'])
        self.assertEqual(reply.json['revision_id'], viewed)
        self.assertEqual(reply.json['line_text'], resume['content'])
        self.assertIsNone(reply.json['review_seconds'])
        with self.app.app_context():
            self.assertEqual(database.get_review_start(resume_id, peer_id), started)
            self.assertEqual(database.review_balance(peer_id)['given'], 0)

        content, error = review_content(dict(clarity='Explain the outcome.', formatting='Use headings.',
                                             role_fit='Name the role.', top_changes='Show a project.'))
        self.assertIsNone(error)
        review_fields = {'content': content, 'revision_id': viewed, **old_line}
        with patch('backend.database.get_review_start', return_value=started - 60):
            conflict = self.call('POST', path, review_fields, self.peer)
        self.assertEqual(conflict.status_code, 409)
        self.assertNotIn("Location", conflict.headers)

        review = self.call('POST', path, review_fields, self.peer)
        self.assertEqual(review.status_code, 201)
        self.assertEqual(review.location, f'/api/comments/{review.json["id"]}')
        self.assertEqual(review.json['revision_id'], viewed)
        self.assertEqual(review.json['line_text'], resume['content'])
        with self.app.app_context():
            self.assertIsNone(database.get_review_start(resume_id, peer_id))
            self.assertEqual(database.review_balance(peer_id)['given'], 1)
            self.assertEqual(len(database.list_comments(resume_id)), 3)

    def test_review_reports_a_resume_deleted_before_the_timer_write(self):
        """Return 404 and award no review credit if the résumé disappears before saving."""
        resume = self.resume()
        resume_id = resume['id']
        with self.app.app_context():
            started = int(time.time()) - 360
            database.start_review(resume_id, self.peer['id'], started)
            revision_id = database.get_current_revision(resume_id)['id']
        content, error = review_content(dict(clarity='Explain the outcome.', formatting='Use headings.',
                                             role_fit='Name the role.', top_changes='Show a project.'))
        self.assertIsNone(error)
        create_comment = database.create_comment

        def delete_before_save(resume_id, *args, **kwargs):
            """Delete the résumé after validation and let the original save attempt run."""
            self.assertTrue(database.delete_resume(resume_id))
            return create_comment(resume_id, *args, **kwargs)

        with patch.object(database, 'create_comment', side_effect=delete_before_save):
            response = self.call('POST', f'/api/resumes/{resume_id}/comments', {
                'content': content, 'revision_id': revision_id, 'line_number': 1, 'line_text': resume['content'],
            }, self.peer)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Location', response.headers)
        with self.app.app_context():
            self.assertIsNone(database.get_review_start(resume_id, self.peer['id']))
            self.assertEqual(database.review_balance(self.peer['id'])['given'], 0)

    def test_owner_cannot_rate_their_own_followup(self):
        """Reject a résumé owner's attempt to rate their own follow-up comment."""
        resume = self.resume()
        result = self.call('POST', f'/api/resumes/{resume["id"]}/comments', {'content': 'My follow-up'})
        cp = f'/api/comments/{result.json["id"]}'
        self.assertEqual(self.call('PUT', cp + '/rating', {'helpful': 1}).status_code, 403)
        self.assertEqual(self.call('PUT', cp + '/exaggeration', {'flagged': 1}).status_code, 403)

    def test_bad_json_and_body_limits_are_rejected_without_server_errors(self):
        """Return client errors for invalid JSON or an oversized request body."""
        for payload in ([], None, 'text', {'content': []}):
            self.assertEqual(self.call('POST', '/api/resumes', payload).status_code in (400, 415), True)
        response = self.call('POST', '/api/resumes', {**self.fields, 'content': 'x' * 270000})
        self.assertEqual(response.status_code, 413)
