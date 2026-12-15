"""CodeConnect integration tests. Run with: python -m pytest -q"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

TEST_DB = tempfile.mktemp(suffix=".db")
os.environ["CODECONNECT_DB"] = TEST_DB
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as codeconnect  # noqa: E402

STUDENTS = ('kavya', 'priyanka', 'maleha', 'saniya', 'vinay')


class CodeConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        codeconnect.app.config.update(TESTING=True, SECRET_KEY='test-secret', WTF_CSRF_ENABLED=False)
        codeconnect.init()

    @classmethod
    def tearDownClass(cls):
        for suffix in ("", "-wal", "-shm"):
            path = Path(TEST_DB + suffix)
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass

    def login(self, username, password='student123'):
        client = codeconnect.app.test_client()
        response = client.post('/', data={'username': username, 'password': password}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        return client

    def sock(self, client):
        return codeconnect.socketio.test_client(codeconnect.app, flask_test_client=client)

    # ---------------------------------------------------------------- built-in content
    def test_builtin_answers_pass_all_test_cases(self):
        from content import ASSESSMENTS, PRACTICE_QUESTIONS, CODE_EXAMPLES, WELCOME_CODE
        self.assertEqual(len(ASSESSMENTS), 6)
        self.assertEqual(len(PRACTICE_QUESTIONS), 6)
        for a in ASSESSMENTS:  # starter code is the model answer
            for inp, expected in [(a['sample_input'], a['expected'])] + codeconnect.cases(a['cases']):
                ok, out, err = codeconnect.run(a['starter'], inp)
                self.assertTrue(ok and codeconnect.outputs_match(out, expected), f"{a['title']}: {inp!r} -> {out!r} {err}")
        for q in PRACTICE_QUESTIONS:
            ok, out, err = codeconnect.run(q['starter'], q['sample_input'])
            self.assertTrue(ok and codeconnect.outputs_match(out, q['expected']), f"{q['title']}: {out!r} {err}")
        self.assertEqual(len(WELCOME_CODE.strip().splitlines()), 5)
        for title, code, stdin in CODE_EXAMPLES + [('welcome', WELCOME_CODE, '')]:
            self.assertLessEqual(len(code.strip().splitlines()), 5, title)
            ok, out, err = codeconnect.run(code, stdin)
            self.assertTrue(ok and out.strip(), f'{title}: {err}')

    def test_content_is_seeded(self):
        with codeconnect.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM practice_questions').fetchone()[0], 6)
            self.assertIn('Welcome to', c.execute("SELECT code FROM practice_rooms WHERE username='vinay'").fetchone()[0])
        student = self.login('maleha')
        page = student.get('/practice/maleha').data
        self.assertIn(b'Code examples', page)
        self.assertIn(b'Fibonacci Series', page)
        self.assertIn(b'Prime Number Check', student.get('/dashboard').data)

    def test_mentor_can_remove_practice_answer(self):
        with codeconnect.conn() as c:
            qid = c.execute("SELECT id FROM practice_questions WHERE title='Leap Year'").fetchone()[0]
        mentor = self.login('mentor', 'mentor123')
        self.assertIn(b'Answer included', mentor.get('/practice/manage').data)
        r = mentor.post(f'/practice/question/{qid}/clear-answer', follow_redirects=True)
        self.assertIn(b'Answer removed', r.data)
        with codeconnect.conn() as c:
            self.assertEqual(c.execute('SELECT starter FROM practice_questions WHERE id=?', (qid,)).fetchone()[0], '')
        self.assertEqual(self.login('kavya').post(f'/practice/question/{qid}/clear-answer').status_code, 302)

    # ---------------------------------------------------------------- accounts
    def test_signup_with_join_code(self):
        client = codeconnect.app.test_client()
        data = {'full_name': 'Arjun Rao', 'username': 'arjun', 'email': 'arjun@example.com',
                'password': 'secret123', 'confirm': 'secret123', 'join_code': 'WRONG000'}
        bad = client.post('/signup', data=data)
        self.assertIn(b'join code is not valid', bad.data)
        data['join_code'] = codeconnect.setting('join_code').lower()
        ok = client.post('/signup', data=data, follow_redirects=True)
        self.assertIn(b'Your account has been created', ok.data)
        self.assertEqual(client.get('/practice/arjun').status_code, 200)
        dup = codeconnect.app.test_client().post('/signup', data=data)
        self.assertIn(b'already exists', dup.data)
        weak = dict(data, username='arjun2', email='a2@example.com', password='short', confirm='short')
        self.assertIn(b'at least 8', codeconnect.app.test_client().post('/signup', data=weak).data)
        # sign in by email
        self.login('arjun@example.com', 'secret123')

    def test_account_profile_and_password(self):
        client = self.login('saniya')
        r = client.post('/account', data={'action': 'password', 'current': 'nope', 'password': 'newpass123', 'confirm': 'newpass123'}, follow_redirects=True)
        self.assertIn(b'current password is incorrect', r.data)
        r = client.post('/account', data={'action': 'password', 'current': 'student123', 'password': 'newpass123', 'confirm': 'newpass123'}, follow_redirects=True)
        self.assertIn(b'Password changed', r.data)
        self.login('saniya', 'newpass123')
        r = client.post('/account', data={'action': 'profile', 'full_name': 'Saniya P', 'email': 'saniya@example.com'}, follow_redirects=True)
        self.assertIn(b'Profile updated', r.data)
        self.assertIn(b'Saniya P', r.data)
        client.post('/account', data={'action': 'password', 'current': 'newpass123', 'password': 'student123x', 'confirm': 'student123x'})
        with codeconnect.conn() as c:
            c.execute('UPDATE users SET password_hash=?, full_name=? WHERE username=?',
                      (codeconnect.generate_password_hash('student123'), 'Saniya Patel', 'saniya'))

    def test_mentor_manages_students(self):
        mentor = self.login('mentor', 'mentor123')
        r = mentor.post('/students', data={'full_name': 'Rahul Verma', 'username': 'rahul', 'email': ''}, follow_redirects=True)
        self.assertIn(b'Temporary password', r.data)
        temp = re.search(rb'Temporary password: ([A-Za-z0-9]+)', r.data).group(1).decode()
        self.login('rahul', temp)
        r = mentor.post('/students/rahul/reset-password', follow_redirects=True)
        new = re.search(rb'Temporary password: ([A-Za-z0-9]+)', r.data).group(1).decode()
        self.assertNotEqual(temp, new)
        mentor.post('/students/rahul/toggle')
        blocked = codeconnect.app.test_client().post('/', data={'username': 'rahul', 'password': new})
        self.assertEqual(blocked.status_code, 403)
        mentor.post('/students/rahul/toggle')
        self.login('rahul', new)
        old_code = codeconnect.setting('join_code')
        mentor.post('/students/join-code')
        self.assertNotEqual(old_code, codeconnect.setting('join_code'))
        student = self.login('kavya')
        self.assertEqual(student.get('/students').status_code, 302)
        self.assertEqual(student.post('/students/vinay/reset-password').status_code, 302)

    # ---------------------------------------------------------------- auth & pages
    def test_landing_and_bad_login(self):
        client = codeconnect.app.test_client()
        self.assertIn(b'Sign in', client.get('/').data)
        bad = client.post('/', data={'username': 'kavya', 'password': 'wrong'})
        self.assertEqual(bad.status_code, 401)
        self.assertIn(b'Incorrect username or password', bad.data)

    def test_csrf_rejects_missing_token(self):
        codeconnect.app.config['WTF_CSRF_ENABLED'] = True
        try:
            client = codeconnect.app.test_client()
            client.post('/', data={'username': 'kavya', 'password': 'student123'})
            with client.session_transaction() as sess:
                self.assertNotIn('username', sess)
            api = self.login('kavya')
            r = api.post('/api/run', json={'code': 'print(1)'})
            self.assertEqual(r.status_code, 400)
            self.assertIn('expired', r.get_json()['error'])
        finally:
            codeconnect.app.config['WTF_CSRF_ENABLED'] = False

    def test_all_pages_render(self):
        student = self.login('kavya')
        for url in ('/dashboard', '/practice/kavya', '/account'):
            self.assertEqual(student.get(url).status_code, 200, url)
        mentor = self.login('mentor', 'mentor123')
        for url in ('/mentor', '/performance', '/practice', '/practice/manage', '/assessment/new', '/practice/vinay', '/students', '/account'):
            self.assertEqual(mentor.get(url).status_code, 200, url)
        self.assertEqual(mentor.get('/does-not-exist').status_code, 404)
        self.assertEqual(student.get('/static/js/app.js').status_code, 200)
        self.assertEqual(student.get('/static/vendor/socket.io.min.js').status_code, 200)

    def test_role_protection_and_api_json_401(self):
        anon = codeconnect.app.test_client()
        r = anon.post('/api/run', json={'code': 'print(1)'})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(r.get_json()['ok'])
        self.assertEqual(anon.get('/mentor').status_code, 302)
        student = self.login('kavya')
        self.assertEqual(student.get('/mentor').status_code, 302)
        self.assertEqual(student.get('/practice/vinay').status_code, 403)

    # ---------------------------------------------------------------- practice rooms
    def test_five_student_accounts_and_private_rooms(self):
        for username in STUDENTS:
            client = self.login(username)
            response = client.get('/practice', follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            full = dict(codeconnect.SEED_STUDENTS)[username]
            self.assertIn((full + "'s Practice Room").encode(), response.data)
            other = 'priyanka' if username != 'priyanka' else 'kavya'
            self.assertEqual(client.get('/practice/' + other).status_code, 403)

    def test_mentor_can_open_and_save_each_room(self):
        client = self.login('mentor', 'mentor123')
        rooms = client.get('/practice')
        for username in STUDENTS:
            self.assertIn(username.title().encode(), rooms.data)
            self.assertEqual(client.get('/practice/' + username).status_code, 200)
            response = client.post('/practice/' + username + '/save', data={'code': 'print(7 * 6)'}, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
        r = client.post('/practice/kavya/save', json={'code': 'print(1)'}, headers={'X-Requested-With': 'fetch'})
        self.assertTrue(r.get_json()['ok'])

    def test_practice_run_and_chat(self):
        client = self.login('kavya')
        response = client.post('/practice/kavya/run', json={'code': 'n=int(input())\nprint(n*2)', 'input': '6'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['output'], '12')
        response = client.post('/practice/kavya/chat', data={'message': 'Hello mentor'}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Hello mentor', response.data)
        shared = client.get('/api/shared')
        self.assertEqual(shared.status_code, 200)
        with codeconnect.conn() as db:
            shared_code = db.execute('SELECT code FROM practice_rooms WHERE username=?', ('kavya',)).fetchone()['code']
        self.assertEqual(shared.get_json()['code'], shared_code)

    def test_runner_is_isolated_from_app_folder_and_handles_errors(self):
        client = self.login('saniya')
        r = client.post('/api/run', json={'code': "import os\nprint(os.path.exists('codeconnect.db') or os.path.exists('app.py'))"}).get_json()
        self.assertEqual(r['output'], 'False')
        err = client.post('/api/run', json={'code': 'print(1/0)'}).get_json()
        self.assertFalse(err['ok'])
        self.assertIn('ZeroDivisionError', err['error'])
        loop = client.post('/api/run', json={'code': 'while True: pass'}).get_json()
        self.assertIn('Time limit', loop['error'])

    def test_mentor_can_assign_question_and_feedback(self):
        client = self.login('mentor', 'mentor123')
        response = client.post('/practice/manage', data={
            'title': 'Even or Odd', 'description': 'Check whether a number is even or odd.',
            'assigned_to': 'all', 'starter': 'n=int(input())\nprint(n%2==0)'
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Even or Odd', response.data)
        response = client.post('/practice/kavya/note', data={'mentor_note': 'Good work'}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Good work', response.data)
        student = self.login('kavya')
        self.assertIn(b'Even or Odd', student.get('/practice/kavya').data)
        self.assertIn(b'Good work', student.get('/dashboard').data)

    # ---------------------------------------------------------------- live features
    def test_socketio_room_authorization_and_live_code(self):
        student = self.login('kavya')
        sock = self.sock(student)
        self.assertTrue(sock.emit('join_practice', {'username': 'kavya'}, callback=True)['ok'])
        ack = sock.emit('practice_code_change', {'username': 'kavya', 'code': 'print(99)'}, callback=True)
        self.assertTrue(ack['ok'])
        with codeconnect.conn() as db:
            saved = db.execute('SELECT code FROM practice_rooms WHERE username=?', ('kavya',)).fetchone()['code']
        self.assertEqual(saved, 'print(99)')
        other_sock = self.sock(student)
        self.assertFalse(other_sock.emit('join_practice', {'username': 'vinay'}, callback=True)['ok'])
        other_sock.emit('practice_code_change', {'username': 'vinay', 'code': 'print(0)'})
        with codeconnect.conn() as db:
            untouched = db.execute('SELECT code FROM practice_rooms WHERE username=?', ('vinay',)).fetchone()['code']
        self.assertNotEqual(untouched, 'print(0)')
        sock.disconnect(); other_sock.disconnect()

    def test_anonymous_socket_rejected(self):
        sock = codeconnect.socketio.test_client(codeconnect.app, flask_test_client=codeconnect.app.test_client())
        self.assertFalse(sock.is_connected())

    def test_live_code_chat_presence_between_student_and_mentor(self):
        student_sock = self.sock(self.login('maleha'))
        mentor_sock = self.sock(self.login('mentor', 'mentor123'))
        student_sock.emit('join_practice', {'username': 'maleha'}, callback=True)
        mentor_sock.emit('join_practice', {'username': 'maleha'}, callback=True)
        presence = [e for e in student_sock.get_received() if e['name'] == 'presence']
        names = {p['username'] for p in presence[-1]['args'][0]['people']}
        self.assertEqual(names, {'maleha', 'mentor'})
        self.assertIn('maleha', codeconnect.online_students())
        mentor_sock.get_received()
        student_sock.emit('practice_code_change', {'username': 'maleha', 'code': 'print("hi")'}, callback=True)
        updates = [e for e in mentor_sock.get_received() if e['name'] == 'practice_code_update']
        self.assertEqual(updates[0]['args'][0]['code'], 'print("hi")')
        self.assertTrue(mentor_sock.emit('practice_chat_send', {'username': 'maleha', 'message': 'Try a loop'}, callback=True)['ok'])
        chats = [e for e in student_sock.get_received() if e['name'] == 'practice_chat_message']
        self.assertEqual(chats[0]['args'][0]['message'], 'Try a loop')
        mentor_sock.emit('typing', {'username': 'maleha', 'active': True})
        self.assertTrue(any(e['name'] == 'typing' for e in student_sock.get_received()))
        student_sock.disconnect()
        self.assertNotIn('maleha', codeconnect.online_students())
        mentor_sock.disconnect()

    def test_help_request_notifies_mentor_and_run_is_shared(self):
        student_client = self.login('vinay')
        student_sock = self.sock(student_client)
        mentor_client = self.login('mentor', 'mentor123')
        mentor_sock = self.sock(mentor_client)
        student_sock.emit('join_practice', {'username': 'vinay'}, callback=True)
        mentor_sock.emit('join_practice', {'username': 'vinay'}, callback=True)
        mentor_sock.get_received()
        r = student_client.post('/practice/vinay/help', json={'action': 'raise'})
        self.assertTrue(r.get_json()['active'])
        names = [e['name'] for e in mentor_sock.get_received()]
        self.assertIn('help_update', names)
        self.assertIn('mentor_event', names)
        self.assertIn(b'open help request', mentor_client.get('/mentor').data)
        self.assertEqual(mentor_client.post('/practice/vinay/help', json={'action': 'raise'}).status_code, 400)
        self.assertFalse(mentor_client.post('/practice/vinay/help', json={'action': 'resolve'}).get_json()['active'])
        student_client.post('/practice/vinay/run', json={'code': 'print(5)'})
        runs = [e for e in mentor_sock.get_received() if e['name'] == 'practice_run_result']
        self.assertEqual(runs[-1]['args'][0]['output'], '5')
        self.assertEqual(runs[-1]['args'][0]['by'], 'vinay')
        student_sock.disconnect(); mentor_sock.disconnect()

    # ---------------------------------------------------------------- assessments
    def test_existing_assessment_workflow(self):
        mentor = self.login('mentor', 'mentor123')
        self.assertEqual(mentor.get('/mentor').status_code, 200)
        self.assertEqual(mentor.get('/performance').status_code, 200)
        student = self.login('kavya')
        with codeconnect.conn() as db:
            aid = db.execute('SELECT id FROM assessments ORDER BY id LIMIT 1').fetchone()['id']
        response = student.post(f'/assessment/{aid}/submit', data={
            'code': 'nums=list(map(int,input().split()))\nprint(max(nums))'
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'100<span>/100', response.data)
        self.assertIn(b'Solved', student.get('/dashboard').data)
        self.assertIn(b'kavya', mentor.get('/performance').data)

    def test_hidden_test_cases_not_shown_to_student(self):
        mentor = self.login('mentor', 'mentor123')
        mentor.post('/assessment/new', data={
            'title': 'Square It', 'description': 'Print n squared.', 'starter': '', 'sample_input': '3',
            'expected': '9', 'cases': '3 | 9\n12345 | 152399025\n7 | 49', 'status': 'Published'}, follow_redirects=True)
        with codeconnect.conn() as db:
            aid = db.execute("SELECT id FROM assessments WHERE title='Square It'").fetchone()['id']
        student = self.login('priyanka')
        page = student.get(f'/assessment/{aid}').data
        self.assertIn(b'2 hidden', page)
        self.assertNotIn(b'152399025', page)
        res = student.post(f'/assessment/{aid}/submit', data={'code': 'print(9)'}, follow_redirects=True)
        self.assertIn(b'33<span>/100', res.data)
        self.assertNotIn(b'152399025', res.data)  # hidden expected output stays private
        with codeconnect.conn() as db:
            rid = db.execute('SELECT MAX(id) FROM submissions').fetchone()[0]
        self.assertIn(b'152399025', mentor.get(f'/result/{rid}').data)  # mentor sees every case
        empty = student.post(f'/assessment/{aid}/submit', data={'code': '   '}, follow_redirects=True)
        self.assertIn(b'Write some code before submitting', empty.data)

    def test_assessment_validation_toggle_delete(self):
        mentor = self.login('mentor', 'mentor123')
        bad = mentor.post('/assessment/new', data={'title': 'X', 'description': 'Y', 'cases': 'no separator'}, follow_redirects=True)
        self.assertIn(b'input | expected output', bad.data)
        self.assertIn(b'value="X"', bad.data)  # form keeps what the mentor typed
        mentor.post('/assessment/new', data={'title': 'Temp', 'description': 'd', 'cases': '1 | 1', 'status': 'Draft'})
        with codeconnect.conn() as db:
            aid = db.execute("SELECT id FROM assessments WHERE title='Temp'").fetchone()['id']
        student = self.login('saniya')
        self.assertEqual(student.get(f'/assessment/{aid}').status_code, 302)  # drafts hidden
        mentor.post(f'/assessment/{aid}/toggle')
        self.assertEqual(student.get(f'/assessment/{aid}').status_code, 200)
        mentor.post(f'/assessment/{aid}/delete')
        with codeconnect.conn() as db:
            self.assertIsNone(db.execute('SELECT id FROM assessments WHERE id=?', (aid,)).fetchone())

    def test_healthz(self):
        r = codeconnect.app.test_client().get('/healthz')
        self.assertEqual(r.get_json()['status'], 'ok')


if __name__ == '__main__':
    unittest.main()
