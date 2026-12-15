"""CodeConnect - Real-Time Collaborative Coding & Assessment Platform (Capstone Project 09).

Training institutes lack an integrated platform for conducting coding assessments
and enabling real-time collaboration between students and mentors. CodeConnect
provides live practice rooms (shared editor, chat, presence, help requests,
shared run output), mentor-led assessments with hidden test cases, and
performance analytics in one Flask + Socket.IO application.
"""
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort, g
from flask_socketio import SocketIO, join_room, leave_room, emit
from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf
from werkzeug.security import generate_password_hash, check_password_hash
import re, sqlite3, subprocess, sys, os, json, secrets, string, tempfile, threading, time
from datetime import datetime, timedelta
from functools import wraps

app = Flask(__name__)
APP_ENV = os.environ.get('APP_ENV', 'development').lower()
if APP_ENV == 'production' and not os.environ.get('CODECONNECT_SECRET'):
    raise RuntimeError('Set CODECONNECT_SECRET in the production environment before starting CodeConnect.')
if APP_ENV == 'production' and (not os.environ.get('CODECONNECT_MENTOR_PASSWORD') or 'replace-' in os.environ.get('CODECONNECT_MENTOR_PASSWORD', '')):
    raise RuntimeError('Set a unique CODECONNECT_MENTOR_PASSWORD (initial mentor account) before production startup.')
app.config.update(
    SECRET_KEY=os.environ.get('CODECONNECT_SECRET') or secrets.token_urlsafe(48),
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1',
    PERMANENT_SESSION_LIFETIME=timedelta(days=14), MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    SESSION_REFRESH_EACH_REQUEST=True,
    WTF_CSRF_TIME_LIMIT=3600,
)
if os.environ.get('TRUST_PROXY') == '1':
    # Behind Render/Heroku/Nginx: trust one proxy hop for client IP and https scheme.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
csrf = CSRFProtect(app)
# Default CORS policy: only same-origin pages may open a Socket.IO connection.
# Threading mode works with the development server and gunicorn's gthread worker.
socketio = SocketIO(app, async_mode=os.environ.get('SOCKETIO_ASYNC_MODE', 'threading'))
DB = os.environ.get('CODECONNECT_DB', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'codeconnect.db'))
# Initial accounts created on first start (an empty users table).
INITIAL_MENTOR = ('mentor', 'Course Mentor', os.environ.get('CODECONNECT_MENTOR_PASSWORD', 'mentor123'))
from content import ASSESSMENTS, PRACTICE_QUESTIONS, CODE_EXAMPLES, WELCOME_CODE  # noqa: E402
CONTENT_VERSION = '3'
# Built-in items from earlier content versions that are no longer part of the course.
RETIRED_ASSESSMENTS = ('Second Largest Number', 'Reverse the Words', 'Anagram Check', 'Most Frequent Word',
                       'Temperature Converter', 'Factorial')
RETIRED_PRACTICE = ('Star Triangle', 'Sum and Average', 'Remove Duplicates', 'Character Count',
                    'Circle Area Function', 'Title Case Converter')
SEED_STUDENTS = (('kavya', 'Kavya Reddy'), ('priyanka', 'Priyanka Sharma'), ('maleha', 'Maleha Khan'),
                 ('saniya', 'Saniya Patel'), ('vinay', 'Vinay Kumar'))
SEED_DEMO_STUDENTS = os.environ.get('SEED_DEMO_STUDENTS', '0' if APP_ENV == 'production' else '1') == '1'
STUDENT_PASSWORD = os.environ.get('CODECONNECT_DEMO_PASSWORD', 'student123')
USERNAME_RE = re.compile(r'^[a-z0-9][a-z0-9_.]{2,19}$')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
MIN_PASSWORD = 8
_LOGIN_FAILURES = {}
_LOGIN_LOCK_SECONDS = 60
_LOGIN_MAX_FAILURES = 8
MAX_CODE, MAX_INPUT, MAX_OUTPUT = 20000, 5000, 10000

# Live presence: practice room -> {socket sid: {"username", "role"}}
_PRESENCE = {}
_PRESENCE_LOCK = threading.Lock()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if APP_ENV == 'production':
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    return response


def wants_json():
    return (request.path.startswith('/api/') or request.is_json
            or request.headers.get('X-Requested-With') == 'fetch'
            or request.accept_mimetypes.best == 'application/json')


@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    if wants_json():
        return jsonify(ok=False, error='Your session expired. Refresh the page and try again.'), 400
    flash('The form expired. Please try again.', 'error')
    return redirect(request.referrer or url_for('index'))


@app.errorhandler(403)
def forbidden(e):
    if wants_json():
        return jsonify(ok=False, error='Permission denied.'), 403
    return render_template('error.html', code=403, title='Access denied',
                           message='This workspace belongs to someone else. Each practice room is private to its student and the mentor.'), 403


@app.errorhandler(404)
def not_found(e):
    if wants_json():
        return jsonify(ok=False, error='Not found.'), 404
    return render_template('error.html', code=404, title='Page not found',
                           message='The page you are looking for does not exist or was moved.'), 404


@app.get('/favicon.ico')
def favicon():
    return redirect(url_for('static', filename='favicon.svg'), 301)


@app.get('/healthz')
def healthz():
    try:
        with conn() as c:
            c.execute('SELECT 1').fetchone()
        return jsonify(status='ok', database='ok')
    except sqlite3.Error:
        return jsonify(status='error', database='unavailable'), 503


@app.context_processor
def inject_helpers():
    help_count = 0
    if session.get('role') == 'mentor':
        try:
            with conn() as c:
                help_count = c.execute("SELECT COUNT(*) FROM practice_rooms WHERE help_requested<>''").fetchone()[0]
        except sqlite3.Error:
            help_count = 0
    return {'csrf_token': generate_csrf, 'students': students() if session.get('username') else [],
            'help_count': help_count, 'current_user': current_user()}


@app.template_filter('display_name')
def display_name(username):
    user = user_map().get(username)
    return user['full_name'] if user and user['full_name'] else (username or '').title()


@app.template_filter('task_meta')
def task_meta(description):
    """Split 'Difficulty: X · Topic: Y' header from a description -> (difficulty, topic, body)."""
    text = description or ''
    first, _, rest = text.partition('\n')
    m = re.match(r'^Difficulty:\s*(\w+)\s*·\s*Topic:\s*(.+)$', first.strip())
    if not m:
        return '', '', text
    return m.group(1), m.group(2).strip(), rest.strip()


@app.template_filter('avatar_class')
def avatar_class(username):
    user = user_map().get(username)
    if user and user['role'] == 'mentor':
        return 'av-mentor'
    return 'av-%d' % (sum(map(ord, username or '')) % 6)


@app.template_filter('initials')
def initials(username):
    parts = display_name(username).split()
    return ((parts[0][0] + (parts[-1][0] if len(parts) > 1 else '')) if parts else '?').upper()


def now():
    return datetime.now().strftime('%d-%m-%Y %H:%M:%S')


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def conn():
    c = sqlite3.connect(DB, timeout=15, factory=ClosingConnection)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA busy_timeout=15000')
    return c


def init():
    with conn() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS assessments(id INTEGER PRIMARY KEY, title TEXT, description TEXT, starter TEXT, sample_input TEXT, expected TEXT, cases TEXT, status TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS submissions(id INTEGER PRIMARY KEY, username TEXT, aid INTEGER, code TEXT, passed INTEGER, total INTEGER, score INTEGER, details TEXT, submitted TEXT);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, room TEXT, username TEXT, role TEXT, message TEXT, sent TEXT);
        CREATE TABLE IF NOT EXISTS shared(id INTEGER PRIMARY KEY CHECK(id=1), code TEXT, updated_by TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, username TEXT, role TEXT, action TEXT, at TEXT);
        CREATE TABLE IF NOT EXISTS practice_rooms(username TEXT PRIMARY KEY, code TEXT NOT NULL DEFAULT '', updated_by TEXT DEFAULT '', updated TEXT DEFAULT '', mentor_note TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS practice_questions(id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, starter TEXT DEFAULT '', sample_input TEXT DEFAULT '', expected TEXT DEFAULT '', assigned_to TEXT NOT NULL DEFAULT 'all', created_by TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS practice_runs(id INTEGER PRIMARY KEY, username TEXT, code TEXT, input TEXT, output TEXT, error TEXT, ran TEXT);
        CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, full_name TEXT NOT NULL, email TEXT UNIQUE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('student','mentor')),
            active INTEGER NOT NULL DEFAULT 1, created TEXT, last_login TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT OR IGNORE INTO shared VALUES(1,'','','');
        ''')
        # Lightweight migrations for databases created by earlier versions.
        room_cols = {r['name'] for r in c.execute('PRAGMA table_info(practice_rooms)')}
        if 'help_requested' not in room_cols:
            c.execute("ALTER TABLE practice_rooms ADD COLUMN help_requested TEXT DEFAULT ''")
        run_cols = {r['name'] for r in c.execute('PRAGMA table_info(practice_runs)')}
        if 'ran_by' not in run_cols:
            c.execute("ALTER TABLE practice_runs ADD COLUMN ran_by TEXT DEFAULT ''")
        if c.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
            username, name, password = INITIAL_MENTOR
            c.execute('INSERT INTO users(username,full_name,email,password_hash,role,created) VALUES(?,?,?,?,?,?)',
                      (username, name, None, generate_password_hash(password), 'mentor', now()))
            if SEED_DEMO_STUDENTS:
                for username, name in SEED_STUDENTS:
                    c.execute('INSERT INTO users(username,full_name,email,password_hash,role,created) VALUES(?,?,?,?,?,?)',
                              (username, name, None, generate_password_hash(STUDENT_PASSWORD), 'student', now()))
        c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', ('join_code', new_join_code()))
        for row in c.execute("SELECT username FROM users WHERE role='student'").fetchall():
            c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)', (row['username'], WELCOME_CODE, '', now(), ''))
        seed_content(c)


def seed_content(c):
    """Add the built-in course content once per database (runs again only when CONTENT_VERSION changes)."""
    done = c.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()
    if done and done['value'] == CONTENT_VERSION:
        return
    c.executemany('DELETE FROM assessments WHERE title=?', [(t,) for t in RETIRED_ASSESSMENTS])
    c.executemany("DELETE FROM practice_questions WHERE title=? AND created_by=?", [(t, INITIAL_MENTOR[0]) for t in RETIRED_PRACTICE])
    have = {r['title'] for r in c.execute('SELECT title FROM assessments')}
    for a in ASSESSMENTS:
        if a['title'] in have:
            c.execute('UPDATE assessments SET starter=? WHERE title=?', (a['starter'], a['title']))
        else:
            c.execute('INSERT INTO assessments(title,description,starter,sample_input,expected,cases,status,created) VALUES(?,?,?,?,?,?,?,?)',
                      (a['title'], a['description'], a['starter'], a['sample_input'], a['expected'], a['cases'], 'Published', now()))
    for q in PRACTICE_QUESTIONS:  # keep one copy of each built-in question
        c.execute('DELETE FROM practice_questions WHERE title=? AND id > (SELECT MIN(id) FROM practice_questions WHERE title=?)',
                  (q['title'], q['title']))
    have = {r['title'] for r in c.execute('SELECT title FROM practice_questions')}
    for q in PRACTICE_QUESTIONS:
        if q['title'] in have:
            c.execute('UPDATE practice_questions SET starter=? WHERE title=?', (q['starter'], q['title']))
        else:
            c.execute('INSERT INTO practice_questions(title,description,starter,sample_input,expected,assigned_to,created_by,created) VALUES(?,?,?,?,?,?,?,?)',
                      (q['title'], q['description'], q['starter'], q['sample_input'], q['expected'], 'all', INITIAL_MENTOR[0], now()))
    c.execute("UPDATE practice_rooms SET code=? WHERE COALESCE(updated_by,'')=''", (WELCOME_CODE,))
    c.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', ('content_version', CONTENT_VERSION))


def new_join_code():
    alphabet = string.ascii_uppercase + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(8))


def new_temp_password():
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(10))


def setting(key):
    with conn() as c:
        row = c.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else ''


def user_map():
    """All users keyed by username, cached for the current request."""
    if 'user_map' not in g:
        with conn() as c:
            g.user_map = {r['username']: r for r in c.execute('SELECT * FROM users')}
    return g.user_map


def current_user():
    return user_map().get(session.get('username')) if session.get('username') else None


def students(include_inactive=False):
    return sorted(u for u, r in user_map().items()
                  if r['role'] == 'student' and (include_inactive or r['active']))


def is_student(username):
    user = user_map().get(username)
    return bool(user and user['role'] == 'student')


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD:
        return f'Password must be at least {MIN_PASSWORD} characters.'
    if not (re.search(r'[A-Za-z]', password) and re.search(r'\d', password)):
        return 'Password must contain both letters and numbers.'
    if password != confirm:
        return 'Passwords do not match.'
    return None


def start_session(user, remember):
    session.clear()
    session.permanent = bool(remember)
    session['username'] = user['username']
    session['role'] = user['role']
    with conn() as c:
        c.execute('UPDATE users SET last_login=? WHERE username=?', (now(), user['username']))


def log(action):
    if session.get('username'):
        with conn() as c:
            c.execute('INSERT INTO activity(username,role,action,at) VALUES(?,?,?,?)', (session['username'], session['role'], action, now()))


def need(role=None):
    def deco(fn):
        @wraps(fn)
        def wrap(*a, **k):
            user = current_user()
            if session.get('username') and (not user or not user['active']):
                session.clear()
                flash('Your account is not active. Contact your mentor.', 'error')
                return redirect(url_for('index'))
            if not session.get('username'):
                if wants_json():
                    return jsonify(ok=False, error='Please sign in again.'), 401
                flash('Please sign in to continue.', 'error')
                return redirect(url_for('index'))
            if role and session.get('role') != role:
                if wants_json():
                    return jsonify(ok=False, error='Permission denied.'), 403
                flash('You do not have permission to open that page.', 'error')
                return redirect(url_for('mentor') if session.get('role') == 'mentor' else url_for('dashboard'))
            return fn(*a, **k)
        return wrap
    return deco


def can_access_room(username):
    return is_student(username) and session.get('username') and (
        session.get('role') == 'mentor' or session.get('username') == username)


def cases(raw):
    out = []
    for line in (raw or '').splitlines():
        if line.strip():
            if '|' not in line:
                raise ValueError('Each test case must be: input | expected output')
            x, y = line.split('|', 1)
            out.append((x.strip(), y.strip()))
    return out


RUNNER_ENABLED = os.environ.get('ENABLE_CODE_RUNNER', '0') == '1'


def _limit_child():
    """Linux/macOS only: cap CPU time, memory, file size and process count for submitted code."""
    import resource
    limits = ((resource.RLIMIT_CPU, 4), (resource.RLIMIT_AS, 256 * 1024 * 1024),
              (resource.RLIMIT_FSIZE, 1024 * 1024), (resource.RLIMIT_NPROC, 64))
    for res, value in limits:
        try:
            resource.setrlimit(res, (value, value))
        except (ValueError, OSError):
            pass


def run(code, inp):
    """Run Python code for the local classroom runner (NOT a security sandbox)."""
    if APP_ENV == 'production' and not RUNNER_ENABLED:
        return False, '', 'Code execution is disabled on this server. Set ENABLE_CODE_RUNNER=1 for a demo deployment.'
    # Run in an empty temporary directory with a minimal environment.
    env = {'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
    for key in ('SYSTEMROOT', 'PATH', 'TEMP', 'TMP'):
        if os.environ.get(key):
            env[key] = os.environ[key]
    try:
        with tempfile.TemporaryDirectory(prefix='cc_run_') as workdir:
            p = subprocess.run([sys.executable, '-I', '-c', code], input=inp, text=True, encoding='utf-8',
                               errors='replace', capture_output=True, timeout=4, cwd=workdir, env=env,
                               preexec_fn=_limit_child if os.name == 'posix' else None)
        out, err = p.stdout.rstrip(), p.stderr.strip()
        if len(out) > MAX_OUTPUT:
            out = out[:MAX_OUTPUT] + '\n... output truncated ...'
        # Show only the useful part of a traceback (drop the "File <string>" noise header).
        if err:
            err = err.replace('File "<string>", ', '')[-MAX_OUTPUT:]
        return p.returncode == 0, out, err
    except subprocess.TimeoutExpired:
        return False, '', 'Time limit exceeded (4 seconds). Check for an infinite loop or a missing input value.'
    except Exception as exc:
        return False, '', str(exc)


def outputs_match(actual, expected):
    """Compare program output ignoring trailing spaces and blank trailing lines."""
    norm = lambda s: '\n'.join(line.rstrip() for line in (s or '').strip().splitlines())
    return norm(actual) == norm(expected)


@app.route('/', methods=['GET', 'POST'])
def index():
    status = 200
    if request.method == 'POST':
        u = request.form.get('username', '').strip().lower()
        p = request.form.get('password', '')
        remember = request.form.get('remember') == 'on'
        ip = request.remote_addr or 'unknown'
        stamp = time.time()
        if len(_LOGIN_FAILURES) > 5000:  # keep the in-memory throttle table bounded
            for key in [k for k, (_, until) in _LOGIN_FAILURES.items() if until < stamp]:
                _LOGIN_FAILURES.pop(key, None)
        failures, locked_until = _LOGIN_FAILURES.get(ip, (0, 0))
        if locked_until > stamp:
            flash('Too many failed attempts. Please wait one minute and try again.', 'error')
            return render_template('index.html'), 429
        with conn() as c:
            user = c.execute('SELECT * FROM users WHERE username=? OR lower(email)=?', (u, u)).fetchone()
        if user and check_password_hash(user['password_hash'], p):
            if not user['active']:
                flash('This account has been deactivated. Contact your mentor.', 'error')
                return render_template('index.html'), 403
            _LOGIN_FAILURES.pop(ip, None)
            start_session(user, remember)
            log('signed in')
            return redirect(url_for('mentor') if session['role'] == 'mentor' else url_for('dashboard'))
        failures += 1
        _LOGIN_FAILURES[ip] = (0, stamp + _LOGIN_LOCK_SECONDS) if failures >= _LOGIN_MAX_FAILURES else (failures, 0)
        flash('Incorrect username or password.', 'error')
        status = 401
    if session.get('role') == 'mentor':
        return redirect(url_for('mentor'))
    if session.get('role') == 'student':
        return redirect(url_for('dashboard'))
    return render_template('index.html'), status


@app.route('/logout', methods=['POST'])
@need()
def logout():
    log('signed out')
    session.clear()
    flash('You have been signed out.', 'success')
    return redirect(url_for('index'))


@app.route('/dashboard')
@need('student')
def dashboard():
    me = session['username']
    with conn() as c:
        a = c.execute("SELECT * FROM assessments WHERE status='Published' ORDER BY id").fetchall()
        s = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid WHERE username=? ORDER BY s.id DESC', (me,)).fetchall()
        best = {r['aid']: r['best'] for r in c.execute('SELECT aid, MAX(score) best FROM submissions WHERE username=? GROUP BY aid', (me,))}
        room = c.execute('SELECT * FROM practice_rooms WHERE username=?', (me,)).fetchone()
        qcount = c.execute("SELECT COUNT(*) FROM practice_questions WHERE assigned_to IN (?, 'all')", (me,)).fetchone()[0]
        runs = c.execute('SELECT COUNT(*) FROM practice_runs WHERE username=?', (me,)).fetchone()[0]
        unread = c.execute("SELECT COUNT(*) FROM messages WHERE room=? AND role='mentor'", (me,)).fetchone()[0]
    solved = sum(1 for x in a if best.get(x['id']) == 100)
    return render_template('dashboard.html', assessments=a, submissions=s, best=best, room=room,
                           question_count=qcount, run_count=runs, mentor_messages=unread, solved=solved)


@app.route('/mentor')
@need('mentor')
def mentor():
    with conn() as c:
        a = c.execute('SELECT a.*, (SELECT COUNT(*) FROM submissions s WHERE s.aid=a.id) attempts, '
                      '(SELECT ROUND(AVG(score)) FROM submissions s WHERE s.aid=a.id) avg_score '
                      'FROM assessments a ORDER BY id DESC').fetchall()
        s = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid ORDER BY s.id DESC LIMIT 10').fetchall()
        act = c.execute('SELECT * FROM activity ORDER BY id DESC LIMIT 12').fetchall()
        avg = c.execute('SELECT AVG(score) FROM submissions').fetchone()[0] or 0
        total = c.execute('SELECT COUNT(*) FROM submissions').fetchone()[0]
        help_rooms = c.execute("SELECT username, help_requested FROM practice_rooms WHERE help_requested<>'' ORDER BY username").fetchall()
    return render_template('mentor.html', assessments=a, submissions=s, activity=act, average=round(avg),
                           total_submissions=total, help_rooms=help_rooms, online=online_students())


@app.route('/assessment/new', methods=['GET', 'POST'])
@app.route('/assessment/<int:aid>/edit', methods=['GET', 'POST'])
@need('mentor')
def assessment_form(aid=None):
    old = None
    if aid:
        with conn() as c:
            old = c.execute('SELECT * FROM assessments WHERE id=?', (aid,)).fetchone()
        if not old:
            flash('Assessment not found.', 'error')
            return redirect(url_for('mentor'))
    form = None
    if request.method == 'POST':
        form = request.form
        title = request.form.get('title', '').strip()
        desc = request.form.get('description', '').strip()
        starter = request.form.get('starter', '')
        si = request.form.get('sample_input', '')
        expected = request.form.get('expected', '').strip()
        raw = request.form.get('cases', '')
        status = request.form.get('status', 'Published')
        try:
            if not title or not desc:
                raise ValueError('Fill in the assessment title and problem statement.')
            if not cases(raw):
                raise ValueError('Add at least one test case in the format: input | expected output')
            if status not in ('Published', 'Draft'):
                status = 'Draft'
            with conn() as c:
                if aid:
                    c.execute('UPDATE assessments SET title=?,description=?,starter=?,sample_input=?,expected=?,cases=?,status=? WHERE id=?', (title, desc, starter, si, expected, raw, status, aid))
                else:
                    c.execute('INSERT INTO assessments(title,description,starter,sample_input,expected,cases,status,created) VALUES(?,?,?,?,?,?,?,?)', (title, desc, starter, si, expected, raw, status, now()))
            log(('updated' if aid else 'created') + ' assessment: ' + title)
            flash('Assessment saved successfully.', 'success')
            return redirect(url_for('mentor'))
        except ValueError as e:
            flash(str(e), 'error')
    return render_template('assessment_form.html', a=old, form=form)


@app.route('/assessment/<int:aid>/toggle', methods=['POST'])
@need('mentor')
def toggle(aid):
    with conn() as c:
        a = c.execute('SELECT status,title FROM assessments WHERE id=?', (aid,)).fetchone()
        if a:
            new = 'Draft' if a['status'] == 'Published' else 'Published'
            c.execute('UPDATE assessments SET status=? WHERE id=?', (new, aid))
            flash(f'"{a["title"]}" is now {"published" if new == "Published" else "a draft (hidden from students)"}.', 'success')
    return redirect(url_for('mentor'))


@app.route('/assessment/<int:aid>/delete', methods=['POST'])
@need('mentor')
def delete(aid):
    with conn() as c:
        c.execute('DELETE FROM assessments WHERE id=?', (aid,))
    flash('Assessment deleted. Existing submissions remain in the performance report.', 'success')
    return redirect(url_for('mentor'))


@app.route('/assessment/<int:aid>')
@need('student')
def editor(aid):
    with conn() as c:
        a = c.execute("SELECT * FROM assessments WHERE id=? AND status='Published'", (aid,)).fetchone()
        best = c.execute('SELECT MAX(score) FROM submissions WHERE username=? AND aid=?', (session['username'], aid)).fetchone()[0]
    if not a:
        flash('Assessment unavailable.', 'error')
        return redirect(url_for('dashboard'))
    try:
        tc = cases(a['cases'])
    except ValueError:
        tc = []
    # Only the first test case is shown to students; the rest are used for grading only.
    return render_template('editor.html', a=a, sample_case=tc[0] if tc else None,
                           hidden_count=max(len(tc) - 1, 0), best=best)


@app.route('/api/run', methods=['POST'])
@need()
def run_api():
    d = request.get_json(silent=True) or {}
    code, inp = d.get('code', ''), d.get('input', '')
    if not isinstance(code, str) or not isinstance(inp, str):
        return jsonify(ok=False, output='', error='Code and input must be text.'), 400
    if len(code) > MAX_CODE or len(inp) > MAX_INPUT:
        return jsonify(ok=False, output='', error='Code or input is too large.'), 400
    if not code.strip():
        return jsonify(ok=False, output='', error='Please enter code first.'), 400
    started = time.perf_counter()
    ok, out, err = run(code, inp)
    return jsonify(ok=ok, output=out, error=err, ms=round((time.perf_counter() - started) * 1000))


@app.route('/assessment/<int:aid>/submit', methods=['POST'])
@need('student')
def submit(aid):
    with conn() as c:
        a = c.execute("SELECT * FROM assessments WHERE id=? AND status='Published'", (aid,)).fetchone()
    if not a:
        flash('Assessment is not available.', 'error')
        return redirect(url_for('dashboard'))
    code = request.form.get('code', '')
    if not code.strip():
        flash('Write some code before submitting.', 'error')
        return redirect(url_for('editor', aid=aid))
    if len(code) > MAX_CODE:
        flash('Code is too large to submit.', 'error')
        return redirect(url_for('editor', aid=aid))
    details, passed = [], 0
    try:
        tc = cases(a['cases'])
    except ValueError:
        tc = []
    for i, (inp, exp) in enumerate(tc, 1):
        ok, out, err = run(code, inp)
        yes = ok and outputs_match(out, exp)
        passed += int(yes)
        details.append({'n': i, 'pass': yes, 'input': inp, 'expected': exp, 'actual': out if ok else err})
    total = len(tc)
    score = round(passed * 100 / total) if total else 0
    with conn() as c:
        cur = c.execute('INSERT INTO submissions(username,aid,code,passed,total,score,details,submitted) VALUES(?,?,?,?,?,?,?,?)', (session['username'], aid, code, passed, total, score, json.dumps(details), now()))
        rid = cur.lastrowid
    log(f'submitted assessment: {a["title"]} ({score}/100)')
    socketio.emit('mentor_event', {'kind': 'submission', 'username': session['username'],
                                   'text': f'{session["username"].title()} scored {score}/100 on "{a["title"]}"'}, to='mentors')
    return redirect(url_for('result', rid=rid))


@app.route('/result/<int:rid>')
@need()
def result(rid):
    with conn() as c:
        r = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid WHERE s.id=?', (rid,)).fetchone()
    if not r or (session['role'] != 'mentor' and r['username'] != session['username']):
        flash('Result not found.', 'error')
        return redirect(url_for('mentor') if session['role'] == 'mentor' else url_for('dashboard'))
    return render_template('result.html', r=r, details=json.loads(r['details'] or '[]'))


@app.route('/performance')
@need('mentor')
def performance():
    with conn() as c:
        rows = c.execute('SELECT username,COUNT(*) attempts,MAX(score) best,ROUND(AVG(score)) average, '
                         'SUM(CASE WHEN score=100 THEN 1 ELSE 0 END) perfect FROM submissions GROUP BY username '
                         'ORDER BY average DESC, best DESC').fetchall()
        subs = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid ORDER BY s.id DESC').fetchall()
        practice = {r['username']: r['n'] for r in c.execute('SELECT username, COUNT(*) n FROM practice_runs GROUP BY username')}
        chats = {r['room']: r['n'] for r in c.execute('SELECT room, COUNT(*) n FROM messages GROUP BY room')}
    seen = {r['username'] for r in rows}
    inactive = [s for s in students() if s not in seen]
    return render_template('performance.html', rows=rows, subs=subs, practice=practice, chats=chats, inactive=inactive)


# ---------------------------------------------------------------- Accounts
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if session.get('username'):
        return redirect(url_for('index'))
    form = request.form if request.method == 'POST' else {}
    if request.method == 'POST':
        full_name = form.get('full_name', '').strip()[:80]
        username = form.get('username', '').strip().lower()
        email = form.get('email', '').strip().lower()
        password, confirm = form.get('password', ''), form.get('confirm', '')
        code = form.get('join_code', '').strip().upper()
        error = None
        if not full_name:
            error = 'Enter your full name.'
        elif not USERNAME_RE.match(username):
            error = 'Username must be 3–20 characters: lowercase letters, numbers, dots or underscores.'
        elif not EMAIL_RE.match(email):
            error = 'Enter a valid email address.'
        elif not secrets.compare_digest(code, setting('join_code')):
            error = 'The join code is not valid. Ask your mentor for the current code.'
        else:
            error = validate_password(password, confirm)
        if not error:
            with conn() as c:
                if c.execute('SELECT 1 FROM users WHERE username=? OR lower(email)=?', (username, email)).fetchone():
                    error = 'An account with this username or email already exists.'
                else:
                    c.execute('INSERT INTO users(username,full_name,email,password_hash,role,created) VALUES(?,?,?,?,?,?)',
                              (username, full_name, email, generate_password_hash(password), 'student', now()))
                    c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)',
                              (username, WELCOME_CODE, '', now(), ''))
                    user = c.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
            if not error:
                g.pop('user_map', None)
                start_session(user, False)
                log('created an account')
                socketio.emit('mentor_event', {'kind': 'signup', 'username': username,
                                               'text': f'{full_name} joined as a student'}, to='mentors')
                flash('Your account has been created.', 'success')
                return redirect(url_for('dashboard'))
        flash(error, 'error')
    return render_template('signup.html', form=form)


@app.route('/forgot-password')
def forgot_password():
    return render_template('forgot_password.html')


@app.route('/account', methods=['GET', 'POST'])
@need()
def account():
    user = current_user()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'profile':
            full_name = request.form.get('full_name', '').strip()[:80]
            email = request.form.get('email', '').strip().lower()
            if not full_name:
                flash('Enter your full name.', 'error')
            elif email and not EMAIL_RE.match(email):
                flash('Enter a valid email address.', 'error')
            else:
                with conn() as c:
                    taken = email and c.execute('SELECT 1 FROM users WHERE lower(email)=? AND username<>?', (email, user['username'])).fetchone()
                    if taken:
                        flash('That email address is already in use.', 'error')
                    else:
                        c.execute('UPDATE users SET full_name=?, email=? WHERE username=?', (full_name, email or None, user['username']))
                        flash('Profile updated.', 'success')
        elif action == 'password':
            if not check_password_hash(user['password_hash'], request.form.get('current', '')):
                flash('Your current password is incorrect.', 'error')
            else:
                error = validate_password(request.form.get('password', ''), request.form.get('confirm', ''))
                if error:
                    flash(error, 'error')
                else:
                    with conn() as c:
                        c.execute('UPDATE users SET password_hash=? WHERE username=?',
                                  (generate_password_hash(request.form['password']), user['username']))
                    log('changed their password')
                    flash('Password changed.', 'success')
        return redirect(url_for('account'))
    return render_template('account.html', user=user)


@app.route('/students', methods=['GET', 'POST'])
@need('mentor')
def manage_students():
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()[:80]
        username = request.form.get('username', '').strip().lower()
        email = request.form.get('email', '').strip().lower()
        if not full_name or not USERNAME_RE.match(username):
            flash('Enter a full name and a valid username (3–20 lowercase letters, numbers, dots or underscores).', 'error')
        elif email and not EMAIL_RE.match(email):
            flash('Enter a valid email address.', 'error')
        else:
            temp = new_temp_password()
            with conn() as c:
                if c.execute('SELECT 1 FROM users WHERE username=? OR (lower(email)=? AND ?<>\'\')', (username, email, email)).fetchone():
                    flash('An account with this username or email already exists.', 'error')
                    return redirect(url_for('manage_students'))
                c.execute('INSERT INTO users(username,full_name,email,password_hash,role,created) VALUES(?,?,?,?,?,?)',
                          (username, full_name, email or None, generate_password_hash(temp), 'student', now()))
                c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)',
                          (username, WELCOME_CODE, '', now(), ''))
            log(f'created a student account for {username}')
            flash(f'Account created for {full_name}. Username: {username} · Temporary password: {temp}', 'success')
        return redirect(url_for('manage_students'))
    with conn() as c:
        rows = c.execute(
            "SELECT u.*, (SELECT COUNT(*) FROM submissions s WHERE s.username=u.username) attempts, "
            "(SELECT ROUND(AVG(score)) FROM submissions s WHERE s.username=u.username) average "
            "FROM users u WHERE role='student' ORDER BY active DESC, full_name").fetchall()
    return render_template('students.html', rows=rows, join_code=setting('join_code'), online=online_students())


@app.route('/students/<username>/reset-password', methods=['POST'])
@need('mentor')
def reset_student_password(username):
    if not is_student(username):
        abort(404)
    temp = new_temp_password()
    with conn() as c:
        c.execute('UPDATE users SET password_hash=? WHERE username=?', (generate_password_hash(temp), username))
    log(f'reset the password for {username}')
    flash(f'Password reset for {display_name(username)}. Temporary password: {temp}', 'success')
    return redirect(url_for('manage_students'))


@app.route('/students/<username>/toggle', methods=['POST'])
@need('mentor')
def toggle_student(username):
    user = user_map().get(username)
    if not user or user['role'] != 'student':
        abort(404)
    with conn() as c:
        c.execute('UPDATE users SET active=? WHERE username=?', (0 if user['active'] else 1, username))
    flash(f'{user["full_name"]} has been {"deactivated" if user["active"] else "reactivated"}.', 'success')
    return redirect(url_for('manage_students'))


@app.route('/students/join-code', methods=['POST'])
@need('mentor')
def regenerate_join_code():
    with conn() as c:
        c.execute('UPDATE settings SET value=? WHERE key=?', (new_join_code(), 'join_code'))
    flash('A new join code has been generated. The previous code no longer works.', 'success')
    return redirect(url_for('manage_students'))


# ---------------------------------------------------------------- Practice Rooms
@app.route('/practice')
@need()
def practice():
    if session['role'] == 'student':
        return redirect(url_for('practice_room', username=session['username']))
    with conn() as c:
        for student in students():
            c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)',
                      (student, WELCOME_CODE, '', now(), ''))
        rooms = c.execute(
            'SELECT r.*, (SELECT COUNT(*) FROM messages m WHERE m.room=r.username) message_count, '
            '(SELECT COUNT(*) FROM practice_runs p WHERE p.username=r.username) run_count '
            'FROM practice_rooms r ORDER BY r.username').fetchall()
    active = set(students())
    rooms = [r for r in rooms if r['username'] in active]
    return render_template('practice_rooms.html', rooms=rooms, online=online_students())


@app.route('/practice/<username>', methods=['GET', 'POST'])
@need()
def practice_room(username):
    username = username.lower()
    if not is_student(username):
        abort(404)
    is_mentor = session['role'] == 'mentor'
    if not is_mentor and session['username'] != username:
        abort(403)
    with conn() as c:
        c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)', (username, WELCOME_CODE, '', now(), ''))
        room = c.execute('SELECT * FROM practice_rooms WHERE username=?', (username,)).fetchone()
        msgs = c.execute('SELECT * FROM messages WHERE room=? ORDER BY id DESC LIMIT 100', (username,)).fetchall()
        questions = c.execute("SELECT * FROM practice_questions WHERE assigned_to IN (?, 'all') ORDER BY id", (username,)).fetchall()
        runs = c.execute('SELECT * FROM practice_runs WHERE username=? ORDER BY id DESC LIMIT 8', (username,)).fetchall()
    return render_template('practice.html', room=room, messages=list(reversed(msgs)), questions=questions, runs=runs, is_mentor=is_mentor,
                           examples=CODE_EXAMPLES)


@app.route('/practice/<username>/save', methods=['POST'])
@need()
def save_room_code(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    code = request.form.get('code', '')
    if request.is_json:
        code = (request.get_json(silent=True) or {}).get('code', '')
    if not isinstance(code, str) or len(code) > MAX_CODE:
        if wants_json():
            return jsonify(ok=False, error='Code is too large to save.'), 400
        flash('Code is too large to save.', 'error')
        return redirect(url_for('practice_room', username=username))
    stamp = now()
    with conn() as c:
        c.execute('UPDATE practice_rooms SET code=?,updated_by=?,updated=? WHERE username=?', (code, session['username'], stamp, username))
    if wants_json():
        return jsonify(ok=True, updated_by=session['username'], updated=stamp)
    flash('Practice code saved successfully.', 'success')
    return redirect(url_for('practice_room', username=username))


@app.route('/practice/<username>/note', methods=['POST'])
@need('mentor')
def save_mentor_note(username):
    username = username.lower()
    if not is_student(username):
        abort(404)
    note = request.form.get('mentor_note', '').strip()[:2000]
    with conn() as c:
        c.execute('UPDATE practice_rooms SET mentor_note=? WHERE username=?', (note, username))
    socketio.emit('note_update', {'note': note}, to='practice:' + username)
    flash('Feedback saved.', 'success')
    return redirect(url_for('practice_room', username=username))


def store_chat(username, msg):
    msg = (msg or '').strip()[:1000]
    if not msg:
        return None
    payload = {'username': session['username'], 'name': display_name(session['username']), 'role': session['role'], 'message': msg, 'sent': now()}
    with conn() as c:
        c.execute('INSERT INTO messages(room,username,role,message,sent) VALUES(?,?,?,?,?)',
                  (username, payload['username'], payload['role'], msg, payload['sent']))
    socketio.emit('practice_chat_message', payload, to='practice:' + username)
    if session['role'] == 'student':
        socketio.emit('mentor_event', {'kind': 'chat', 'username': username,
                                       'text': f'{username.title()}: {msg[:80]}'}, to='mentors')
    return payload


@app.route('/practice/<username>/chat', methods=['POST'])
@need()
def send_practice_message(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    payload = store_chat(username, request.form.get('message', ''))
    if wants_json():
        return jsonify(ok=bool(payload), message=payload)
    return redirect(url_for('practice_room', username=username) + '#chat')


@app.route('/api/practice/<username>/chat')
@need()
def practice_chat_api(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    with conn() as c:
        rows = c.execute('SELECT username,role,message,sent FROM messages WHERE room=? ORDER BY id DESC LIMIT 100', (username,)).fetchall()
    return jsonify([dict(r, name=display_name(r['username'])) for r in reversed(rows)])


@app.route('/practice/<username>/run', methods=['POST'])
@need()
def practice_run(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    data = request.get_json(silent=True) or {}
    code, inp = data.get('code', ''), data.get('input', '')
    if not isinstance(code, str) or not isinstance(inp, str) or len(code) > MAX_CODE or len(inp) > MAX_INPUT:
        return jsonify(ok=False, output='', error='Invalid or oversized code/input.'), 400
    if not code.strip():
        return jsonify(ok=False, output='', error='Please enter Python code first.'), 400
    started = time.perf_counter()
    ok, out, err = run(code, inp)
    ms = round((time.perf_counter() - started) * 1000)
    stamp = now()
    with conn() as c:
        c.execute('INSERT INTO practice_runs(username,code,input,output,error,ran,ran_by) VALUES(?,?,?,?,?,?,?)',
                  (username, code, inp, out, err, stamp, session['username']))
    # Shared console: everyone in the room sees the output of every run.
    socketio.emit('practice_run_result', {'by': session['username'], 'name': display_name(session['username']), 'ok': ok, 'output': out, 'error': err,
                                          'ran': stamp, 'ms': ms}, to='practice:' + username)
    return jsonify(ok=ok, output=out, error=err, ms=ms, ran=stamp)


@app.route('/practice/<username>/help', methods=['POST'])
@need()
def practice_help(username):
    """Student raises/lowers a hand for help; mentor resolves it. Mentors are notified live."""
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    data = request.get_json(silent=True) or request.form
    action = data.get('action', 'raise')
    if action == 'raise' and session['role'] != 'student':
        return jsonify(ok=False, error='Only the student can request help.'), 400
    stamp = now() if action == 'raise' else ''
    with conn() as c:
        c.execute('UPDATE practice_rooms SET help_requested=? WHERE username=?', (stamp, username))
    event = {'username': username, 'active': bool(stamp), 'at': stamp, 'by': session['username']}
    socketio.emit('help_update', event, to='practice:' + username)
    socketio.emit('help_update', event, to='mentors')
    if stamp:
        socketio.emit('mentor_event', {'kind': 'help', 'username': username,
                                       'text': f'{username.title()} raised a hand and needs help'}, to='mentors')
    log(('requested help in ' if stamp else 'resolved help for ') + username + "'s room")
    if wants_json():
        return jsonify(ok=True, active=bool(stamp), at=stamp)
    return redirect(url_for('practice_room', username=username))


@app.route('/practice/manage', methods=['GET', 'POST'])
@need('mentor')
def practice_manage():
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        desc = request.form.get('description', '').strip()
        assigned = request.form.get('assigned_to', 'all')
        starter = request.form.get('starter', '')
        if assigned != 'all' and not is_student(assigned):
            assigned = 'all'
        if not title or not desc:
            flash('Enter a question title and description.', 'error')
        else:
            with conn() as c:
                c.execute('INSERT INTO practice_questions(title,description,starter,sample_input,expected,assigned_to,created_by,created) VALUES(?,?,?,?,?,?,?,?)',
                          (title, desc, starter, request.form.get('sample_input', ''), request.form.get('expected', ''), assigned, session['username'], now()))
            targets = students() if assigned == 'all' else (assigned,)
            for st in targets:
                socketio.emit('question_assigned', {'title': title}, to='practice:' + st)
                socketio.emit('student_event', {'text': f'New practice question: {title}'}, to='user:' + st)
            flash('Practice question assigned successfully.', 'success')
            return redirect(url_for('practice_manage'))
    with conn() as c:
        qs = c.execute('SELECT * FROM practice_questions ORDER BY id').fetchall()
    return render_template('practice_manage.html', questions=qs)


@app.route('/practice/question/<int:qid>/delete', methods=['POST'])
@need('mentor')
def delete_practice_question(qid):
    with conn() as c:
        c.execute('DELETE FROM practice_questions WHERE id=?', (qid,))
    flash('Practice question deleted.', 'success')
    return redirect(url_for('practice_manage'))


@app.route('/practice/question/<int:qid>/clear-answer', methods=['POST'])
@need('mentor')
def clear_practice_answer(qid):
    with conn() as c:
        c.execute("UPDATE practice_questions SET starter='' WHERE id=?", (qid,))
    flash('Answer removed. Students now start this question with an empty editor.', 'success')
    return redirect(url_for('practice_manage'))


# ------------------------------------------------------- Live collaboration (Socket.IO)
def online_students():
    with _PRESENCE_LOCK:
        return sorted({p['username'] for people in _PRESENCE.values() for p in people.values() if p['role'] == 'student'})


def room_people(room):
    with _PRESENCE_LOCK:
        seen, people = set(), []
        for p in _PRESENCE.get(room, {}).values():
            if p['username'] not in seen:
                seen.add(p['username'])
                people.append(p)
        return sorted(people, key=lambda p: (p['role'] != 'mentor', p['username']))


def broadcast_presence(room):
    socketio.emit('presence', {'people': room_people(room)}, to='practice:' + room)
    socketio.emit('online_students', {'online': online_students()}, to='mentors')


@socketio.on('connect')
def socket_connect(auth=None):
    if not session.get('username'):
        return False  # reject anonymous sockets
    join_room('user:' + session['username'])
    if session.get('role') == 'mentor':
        join_room('mentors')
        emit('online_students', {'online': online_students()})


@socketio.on('disconnect')
def socket_disconnect(*args):
    changed = []
    with _PRESENCE_LOCK:
        for room, people in _PRESENCE.items():
            if people.pop(request.sid, None):
                changed.append(room)
    for room in changed:
        broadcast_presence(room)


@socketio.on('join_practice')
def socket_join_practice(data):
    username = str((data or {}).get('username', '')).lower()
    if not can_access_room(username):
        return {'ok': False}
    join_room('practice:' + username)
    with _PRESENCE_LOCK:
        _PRESENCE.setdefault(username, {})[request.sid] = {'username': session['username'], 'name': display_name(session['username']), 'role': session['role']}
    with conn() as c:
        row = c.execute('SELECT code, updated_by, updated, help_requested FROM practice_rooms WHERE username=?', (username,)).fetchone()
    # Late joiners get the latest code immediately.
    emit('practice_code_sync', {'code': row['code'] if row else '', 'by': row['updated_by'] if row else ''})
    broadcast_presence(username)
    return {'ok': True}


@socketio.on('leave_practice')
def socket_leave_practice(data):
    username = str((data or {}).get('username', '')).lower()
    leave_room('practice:' + username)
    with _PRESENCE_LOCK:
        _PRESENCE.get(username, {}).pop(request.sid, None)
    broadcast_presence(username)


@socketio.on('practice_code_change')
def socket_practice_code_change(data):
    data = data or {}
    username = str(data.get('username', '')).lower()
    code = data.get('code', '')
    if not can_access_room(username):
        return {'ok': False}
    if not isinstance(code, str) or len(code) > MAX_CODE:
        return {'ok': False, 'error': 'Code too large'}
    stamp = now()
    with conn() as c:
        c.execute('UPDATE practice_rooms SET code=?,updated_by=?,updated=? WHERE username=?',
                  (code, session['username'], stamp, username))
    emit('practice_code_update', {'code': code, 'by': session['username'], 'cursor': data.get('cursor')},
         to='practice:' + username, include_self=False)
    return {'ok': True, 'updated': stamp}


@socketio.on('practice_chat_send')
def socket_chat_send(data):
    data = data or {}
    username = str(data.get('username', '')).lower()
    if not can_access_room(username):
        return {'ok': False}
    payload = store_chat(username, data.get('message', '') if isinstance(data.get('message'), str) else '')
    return {'ok': bool(payload)}


@socketio.on('typing')
def socket_typing(data):
    username = str((data or {}).get('username', '')).lower()
    if not can_access_room(username):
        return
    emit('typing', {'username': session['username'], 'name': display_name(session['username']), 'active': bool((data or {}).get('active'))},
         to='practice:' + username, include_self=False)


# ---------------------------------------------- Legacy APIs (backward compatibility)
@app.route('/api/shared', methods=['GET', 'POST'])
@need()
def shared_api():
    if session['role'] == 'mentor':
        return jsonify(ok=False, error='Open a specific student Practice Room instead.'), 403
    username = session['username']
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        code = data.get('code', '')
        if not isinstance(code, str) or len(code) > MAX_CODE:
            return jsonify(ok=False, error='Code must be text up to 20,000 characters.'), 400
        updated = now()
        with conn() as c:
            c.execute('UPDATE practice_rooms SET code=?,updated_by=?,updated=? WHERE username=?', (code, username, updated, username))
        return jsonify(ok=True, code=code, updated_by=username, updated=updated)
    with conn() as c:
        r = c.execute('SELECT code,updated_by,updated FROM practice_rooms WHERE username=?', (username,)).fetchone()
    return jsonify(dict(r) if r else {'code': '', 'updated_by': '', 'updated': ''})


@app.route('/api/chat')
@need()
def chat_api():
    if session['role'] == 'mentor':
        return jsonify([])
    with conn() as c:
        rows = c.execute('SELECT username,role,message,sent FROM messages WHERE room=? ORDER BY id DESC LIMIT 100', (session['username'],)).fetchall()
    return jsonify([dict(r, name=display_name(r['username'])) for r in reversed(rows)])


init()

if __name__ == '__main__':
    print('CodeConnect running at http://127.0.0.1:5000')
    socketio.run(app, host='0.0.0.0', port=int(os.environ.get('PORT', '5000')), debug=False, allow_unsafe_werkzeug=True)
