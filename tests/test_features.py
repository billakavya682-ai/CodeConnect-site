"""Tests for deadlines, timers, languages, batches, similarity, leaderboard, reports,
CSV exports, playback, line comments, password reset by email and the email log."""
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

TEST_DB = tempfile.mktemp(suffix=".db")
os.environ["CODECONNECT_DB"] = TEST_DB
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as codeconnect  # noqa: E402


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        codeconnect.DB = TEST_DB  # own database even when run after test_app.py
        codeconnect.app.config.update(TESTING=True, SECRET_KEY='test-secret', WTF_CSRF_ENABLED=False)
        codeconnect.init()

    def login(self, username, password='student123'):
        client = codeconnect.app.test_client()
        r = client.post('/', data={'username': username, 'password': password}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        return client

    def make_assessment(self, title, **extra):
        cols = {'title': title, 'description': 'Print the input.', 'starter': 'print(input())',
                'sample_input': 'hi', 'expected': 'hi', 'cases': 'a | a\nb | b', 'status': 'Published',
                'created': codeconnect.now(), 'due_at': '', 'time_limit': 0, 'batch_id': None}
        cols.update(extra)
        with codeconnect.conn() as c:
            return c.execute(f'INSERT INTO assessments({",".join(cols)}) VALUES({",".join("?" * len(cols))})',
                             tuple(cols.values())).lastrowid

    # ------------------------------------------------------------ languages
    def test_languages_and_javascript_runner(self):
        langs = codeconnect.available_languages()
        self.assertIn('python', langs)
        if shutil.which('node'):
            ok, out, err = codeconnect.run('const l=require("fs").readFileSync(0,"utf8").trim(); console.log("Hi " + l)',
                                           'Asha', 'javascript')
            self.assertTrue(ok, err)
            self.assertEqual(out.strip(), 'Hi Asha')
        self.assertEqual(codeconnect.pick_language('cobol'), 'python')
        student = self.login('kavya')
        r = student.post('/api/run', json={'code': 'print(2+3)', 'input': '', 'language': 'python'})
        self.assertEqual(r.get_json()['output'].strip(), '5')

    # ------------------------------------------------------------ deadlines and timers
    def test_closed_assessment_rejects_submission(self):
        aid = self.make_assessment('Closed one', due_at='2020-01-01T10:00')
        student = self.login('kavya')
        self.assertIn(b'Closed', student.get('/dashboard').data)
        r = student.post(f'/assessment/{aid}/submit', data={'code': 'print(input())'}, follow_redirects=True)
        self.assertIn(b'was not accepted', r.data)
        with codeconnect.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM submissions WHERE aid=?', (aid,)).fetchone()[0], 0)

    def test_time_limit_enforced(self):
        aid = self.make_assessment('Timed one', time_limit=1)
        student = self.login('priyanka')
        page = student.get(f'/assessment/{aid}')
        self.assertEqual(page.status_code, 200)
        # Within time: accepted, duration recorded
        r = student.post(f'/assessment/{aid}/submit', data={'code': 'print(input())', 'language': 'python'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/result/', r.headers['Location'])
        with codeconnect.conn() as c:
            row = c.execute('SELECT score, language FROM submissions WHERE aid=? AND username=?', (aid, 'priyanka')).fetchone()
        self.assertEqual((row['score'], row['language']), (100, 'python'))
        # A new attempt that started too long ago is rejected
        student.get(f'/assessment/{aid}')
        with codeconnect.conn() as c:
            c.execute('UPDATE attempt_starts SET started=? WHERE username=? AND aid=?', (time.time() - 600, 'priyanka', aid))
        r = student.post(f'/assessment/{aid}/submit', data={'code': 'print(input())'}, follow_redirects=True)
        self.assertIn(b'time limit', r.data)

    # ------------------------------------------------------------ batches
    def test_batches_control_visibility(self):
        mentor = self.login('mentor', 'mentor123')
        mentor.post('/students/batches', data={'name': 'Morning'})
        with codeconnect.app.app_context():
            bid = next(k for k, v in codeconnect.batch_names().items() if v == 'Morning')
        mentor.post('/students/saniya/batch', data={'batch_id': str(bid)})
        aid = self.make_assessment('Morning only', batch_id=bid)
        self.assertIn(b'Morning only', self.login('saniya').get('/dashboard').data)
        other = self.login('vinay')
        self.assertNotIn(b'Morning only', other.get('/dashboard').data)
        self.assertEqual(other.get(f'/assessment/{aid}', follow_redirects=True).status_code, 200)
        self.assertIn(b'Assessment unavailable', other.get(f'/assessment/{aid}', follow_redirects=True).data)
        self.assertIn(b'Morning', mentor.get(f'/performance?batch={bid}').data)

    # ------------------------------------------------------------ similarity
    def test_similarity_report(self):
        aid = self.make_assessment('Copy check')
        code = 'n = input()\n# my answer\nprint(n)'
        for u in ('kavya', 'maleha'):
            self.login(u).post(f'/assessment/{aid}/submit', data={'code': code})
        self.assertGreaterEqual(codeconnect.similarity(codeconnect.code_tokens(code), codeconnect.code_tokens('n=input()\nprint(n)  # copied')), 0.9)
        r = self.login('mentor', 'mentor123').get(f'/assessment/{aid}/similarity')
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'100%', r.data)
        self.assertIn(self.login('kavya').get(f'/assessment/{aid}/similarity').status_code, (302, 403))

    # ------------------------------------------------------------ leaderboard, badges, reports, exports
    def test_leaderboard_reports_and_exports(self):
        aid = self.make_assessment('Badge maker')
        student = self.login('vinay')
        r = student.post(f'/assessment/{aid}/submit', data={'code': 'print(input())'}, follow_redirects=True)
        self.assertIn(b'New badge earned', r.data)
        with codeconnect.app.app_context(), codeconnect.conn() as c:
            self.assertIn('first_solve', codeconnect.badge_status(c, 'vinay'))
        self.assertEqual(student.get('/leaderboard').status_code, 200)
        self.assertIn(b'Badge maker', student.get('/report').data)
        mentor = self.login('mentor', 'mentor123')
        self.assertEqual(mentor.get('/students/vinay/report').status_code, 200)
        self.assertIn(student.get('/students/kavya/report').status_code, (302, 403))
        csv1 = mentor.get('/performance/export.csv')
        self.assertEqual(csv1.status_code, 200)
        self.assertIn('text/csv', csv1.headers['Content-Type'])
        self.assertIn(b'vinay', csv1.data)
        csv2 = mentor.get('/performance/submissions.csv')
        self.assertIn(b'Badge maker', csv2.data)
        self.assertIn(student.get('/performance/export.csv').status_code, (302, 403))

    # ------------------------------------------------------------ live view, playback, comments
    def test_live_view_playback_and_comments(self):
        student = self.login('maleha')
        for i in range(3):
            student.post('/practice/maleha/save', json={'code': f'print({i})'})
        frames = student.get('/api/practice/maleha/history').get_json()['frames']
        self.assertGreaterEqual(len(frames), 3)
        self.assertEqual(frames[-1]['code'], 'print(2)')
        self.assertEqual(student.get('/practice/maleha/playback').status_code, 200)
        self.assertEqual(self.login('kavya').get('/api/practice/maleha/history').status_code, 403)
        mentor = self.login('mentor', 'mentor123')
        self.assertIn(b'maleha', mentor.get('/practice/live').data.lower())
        r = mentor.post('/practice/maleha/comments', json={'line': 1, 'line_text': 'print(2)', 'body': 'Use a loop'})
        cid = r.get_json()['comment']['id']
        self.assertEqual(student.post('/practice/maleha/comments', json={'line': 1, 'body': 'x'}).status_code in (302, 403), True)
        self.assertIn(b'Use a loop', student.get('/practice/maleha').data)
        self.assertTrue(student.post(f'/practice/maleha/comments/{cid}/resolve').get_json()['ok'])
        with codeconnect.conn() as c:
            self.assertEqual(c.execute('SELECT resolved FROM line_comments WHERE id=?', (cid,)).fetchone()[0], 1)

    # ------------------------------------------------------------ email: reset link + log
    def test_password_reset_by_email_and_email_log(self):
        with codeconnect.conn() as c:
            c.execute("UPDATE users SET email='saniya@example.com' WHERE username='saniya'")
        client = codeconnect.app.test_client()
        r = client.post('/forgot-password', data={'identifier': 'saniya'}, follow_redirects=True)
        self.assertIn(b'reset link has been sent', r.data)
        with codeconnect.conn() as c:
            mail = c.execute("SELECT * FROM emails WHERE recipient='saniya@example.com' ORDER BY id DESC").fetchone()
        self.assertIsNotNone(mail)
        token = re.search(r'/reset-password/(\S+)', mail['body']).group(1)
        r = client.post(f'/reset-password/{token}', data={'password': 'NewPass123', 'confirm': 'NewPass123'}, follow_redirects=True)
        self.assertIn(b'password has been changed', r.data)
        self.login('saniya', 'NewPass123')
        r = client.get(f'/reset-password/{token}', follow_redirects=True)  # single use
        self.assertIn(b'invalid or has expired', r.data)
        mentor = self.login('mentor', 'mentor123')
        self.assertIn(b'saniya@example.com', mentor.get('/emails').data)
        self.assertEqual(client.get('/emails').status_code, 302)

    # ---------------------------------------------------------------- live mentor pages
    def test_submission_refreshes_mentor_pages_live(self):
        aid = self.make_assessment('Live refresh check')
        mentor = self.login('mentor', 'mentor123')
        msock = codeconnect.socketio.test_client(codeconnect.app, flask_test_client=mentor)
        msock.get_received()
        pages = ['/mentor', '/performance', '/leaderboard', f'/assessment/{aid}/similarity',
                 '/students', '/students/kavya/report']
        for page in pages:  # every mentor page marks the sections that update live
            r = mentor.get(page)
            self.assertEqual(r.status_code, 200, page)
            self.assertIn(b'data-live=', r.data, page)
            self.assertEqual(r.headers.get('Cache-Control'), 'no-store', page)
        before = mentor.get('/performance').data.count(b'Live refresh check')
        student = self.login('kavya')
        student.get(f'/assessment/{aid}')
        r = student.post(f'/assessment/{aid}/submit', data={'code': 'print(input())', 'language': 'python'})
        self.assertEqual(r.status_code, 302)
        events = {e['name']: e['args'][0] for e in msock.get_received()}
        self.assertIn('mentor_event', events)
        self.assertEqual(events['live_refresh'], {'reason': 'submission', 'username': 'kavya', 'aid': aid})
        # the refreshed sections carry the new submission
        self.assertGreater(mentor.get('/performance').data.count(b'Live refresh check'), before)
        self.assertIn(b'Live refresh check', mentor.get('/mentor').data)
        self.assertIn(b'Live refresh check', mentor.get('/students/kavya/report').data)
        # students never receive the mentor refresh event
        ssock = codeconnect.socketio.test_client(codeconnect.app, flask_test_client=student)
        ssock.get_received()
        self.login('maleha').post(f'/assessment/{aid}/submit', data={'code': 'print(input())', 'language': 'python'})
        self.assertNotIn('live_refresh', [e['name'] for e in ssock.get_received()])
        msock.disconnect(); ssock.disconnect()

    def test_signed_out_pages_are_cacheable(self):
        r = codeconnect.app.test_client().get('/')
        self.assertNotEqual(r.headers.get('Cache-Control'), 'no-store')


if __name__ == '__main__':
    unittest.main()
