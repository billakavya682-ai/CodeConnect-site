"""CodeConnect - Real-Time Collaborative Coding & Assessment Platform (Capstone Project 09).

Training institutes lack an integrated platform for conducting coding assessments
and enabling real-time collaboration between students and mentors. CodeConnect
provides live practice rooms (shared editor, chat, presence, help requests,
shared run output), mentor-led assessments with hidden test cases, and
performance analytics in one Flask + Socket.IO application.
"""
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort, g, Response
from flask_socketio import SocketIO, join_room, leave_room, emit
from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf
from werkzeug.security import generate_password_hash, check_password_hash
import csv, difflib, io, re, sqlite3, os, json, secrets, string, threading, time
from datetime import datetime, timedelta
from functools import wraps
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None
import mailer
import runner
from runner import LANGUAGES, TEMPLATES, available_languages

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
try:
    APP_TZ = ZoneInfo(os.environ.get('APP_TIMEZONE', 'Asia/Kolkata')) if ZoneInfo else None
except Exception:  # missing time zone data: fall back to server local time
    APP_TZ = None
TIME_GRACE_SECONDS = 30  # accepted delay between the timer reaching zero and the submission arriving
BADGES = (
    ('first_solve', 'First Solve', 'Score 100 on any assessment', 'target'),
    ('solver_3', 'Problem Solver', 'Score 100 on three assessments', 'check-circle'),
    ('all_clear', 'All Clear', 'Solve every assessment assigned to you', 'flask'),
    ('practice_10', 'Practice Makes Perfect', 'Run code 10 times in the practice room', 'terminal'),
    ('streak_3', '3-Day Streak', 'Practise or submit on three days in a row', 'activity'),
    ('quick', 'Quick Thinker', 'Score 100 within 5 minutes of opening an assessment', 'clock'),
    ('polyglot', 'Polyglot', 'Score 100 in two different programming languages', 'code'),
    ('team_player', 'Team Player', 'Send 10 messages in your practice room', 'message'),
)
_SNAPSHOT_AT = {}
_SNAPSHOT_LOCK = threading.Lock()

# Live presence: practice room -> {socket sid: {"username", "role"}}
_PRESENCE = {}
_PRESENCE_LOCK = threading.Lock()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if session.get('username') and response.mimetype == 'text/html':
        # signed-in pages show live data: never show a stale copy from the browser cache or Back button
        response.headers['Cache-Control'] = 'no-store'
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
    langs = available_languages()
    return {'csrf_token': generate_csrf, 'students': students() if session.get('username') else [],
            'help_count': help_count, 'current_user': current_user(),
            'languages': [(k, LANGUAGES[k]['label']) for k in langs],
            'lang_info': {k: {'label': LANGUAGES[k]['label'], 'mode': LANGUAGES[k]['mode'], 'template': TEMPLATES[k]} for k in langs}}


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


def local_now():
    return datetime.now(APP_TZ).replace(tzinfo=None) if APP_TZ else datetime.now()


def now():
    return local_now().strftime('%d-%m-%Y %H:%M:%S')


def parse_stamp(value):
    try:
        return datetime.strptime(value or '', '%d-%m-%Y %H:%M:%S')
    except ValueError:
        return None


def parse_due(value):
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


@app.template_filter('due_label')
def due_label(value):
    due = parse_due(value)
    return due.strftime('%d %b %Y, %H:%M') if due else ''


def is_closed(a):
    due = parse_due(a['due_at'] if 'due_at' in a.keys() else '')
    return bool(due and local_now() > due)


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
        CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created TEXT);
        CREATE TABLE IF NOT EXISTS attempt_starts(username TEXT NOT NULL, aid INTEGER NOT NULL, started REAL NOT NULL, PRIMARY KEY(username, aid));
        CREATE TABLE IF NOT EXISTS code_history(id INTEGER PRIMARY KEY, username TEXT NOT NULL, code TEXT NOT NULL, author TEXT, at TEXT);
        CREATE INDEX IF NOT EXISTS idx_code_history_user ON code_history(username, id);
        CREATE TABLE IF NOT EXISTS line_comments(id INTEGER PRIMARY KEY, room TEXT NOT NULL, line INTEGER NOT NULL, line_text TEXT,
            body TEXT NOT NULL, author TEXT, created TEXT, resolved INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS emails(id INTEGER PRIMARY KEY, recipient TEXT, subject TEXT, body TEXT, status TEXT, created TEXT);
        INSERT OR IGNORE INTO shared VALUES(1,'','','');
        ''')
        # Lightweight migrations for databases created by earlier versions.
        room_cols = {r['name'] for r in c.execute('PRAGMA table_info(practice_rooms)')}
        if 'help_requested' not in room_cols:
            c.execute("ALTER TABLE practice_rooms ADD COLUMN help_requested TEXT DEFAULT ''")
        for table, column, decl in (('practice_runs', 'ran_by', "TEXT DEFAULT ''"),
                                    ('practice_rooms', 'language', "TEXT DEFAULT 'python'"),
                                    ('assessments', 'due_at', "TEXT DEFAULT ''"),
                                    ('assessments', 'time_limit', 'INTEGER DEFAULT 0'),
                                    ('assessments', 'batch_id', 'INTEGER'),
                                    ('submissions', 'language', "TEXT DEFAULT 'python'"),
                                    ('submissions', 'duration', 'INTEGER DEFAULT 0'),
                                    ('users', 'batch_id', 'INTEGER')):
            if column not in {r['name'] for r in c.execute(f'PRAGMA table_info({table})')}:
                c.execute(f'ALTER TABLE {table} ADD COLUMN {column} {decl}')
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


def batches():
    with conn() as c:
        return c.execute('SELECT b.*, (SELECT COUNT(*) FROM users u WHERE u.batch_id=b.id AND u.active=1) members '
                         'FROM batches b ORDER BY name').fetchall()


def batch_names():
    return {b['id']: b['name'] for b in batches()}


def user_batch(username):
    user = user_map().get(username)
    return user['batch_id'] if user and 'batch_id' in user.keys() else None


def visible_assessments(c, username, published_only=True):
    """Assessments a student can see: all-student assessments plus those for the student's batch."""
    sql = 'SELECT * FROM assessments WHERE (batch_id IS NULL OR batch_id=?)'
    if published_only:
        sql += " AND status='Published'"
    return c.execute(sql + ' ORDER BY id', (user_batch(username) or -1,)).fetchall()


def can_see_assessment(a, username):
    return bool(a) and a['status'] == 'Published' and a['batch_id'] in (None, user_batch(username))


def question_targets(username):
    batch = user_batch(username)
    return (username, 'all', f'batch:{batch}' if batch else 'batch:none')


def badge_status(c, username):
    """Return the set of badge keys a student has earned."""
    subs = c.execute('SELECT aid, score, language, duration, submitted FROM submissions WHERE username=?', (username,)).fetchall()
    solved = {s['aid'] for s in subs if s['score'] == 100}
    visible = {a['id'] for a in visible_assessments(c, username)}
    runs = c.execute('SELECT ran FROM practice_runs WHERE username=?', (username,)).fetchall()
    messages = c.execute('SELECT COUNT(*) FROM messages WHERE room=? AND username=?', (username, username)).fetchone()[0]
    days = sorted({d.date() for d in (parse_stamp(x['submitted']) for x in subs) if d} |
                  {d.date() for d in (parse_stamp(x['ran']) for x in runs) if d})
    streak = best = 0
    for i, day in enumerate(days):
        streak = streak + 1 if i and (day - days[i - 1]).days == 1 else 1
        best = max(best, streak)
    earned = set()
    if solved:
        earned.add('first_solve')
    if len(solved) >= 3:
        earned.add('solver_3')
    if visible and visible <= solved:
        earned.add('all_clear')
    if len(runs) >= 10:
        earned.add('practice_10')
    if best >= 3:
        earned.add('streak_3')
    if any(s['score'] == 100 and 0 < (s['duration'] or 0) <= 300 for s in subs):
        earned.add('quick')
    if len({s['language'] or 'python' for s in subs if s['score'] == 100}) >= 2:
        earned.add('polyglot')
    if messages >= 10:
        earned.add('team_player')
    return earned


def notify(username, subject, body):
    """Email a user if they have an email address on file."""
    user = user_map().get(username)
    if user and user['email'] and user['active']:
        mailer.send(conn, now, user['email'], subject, body + '\n\n- CodeConnect')


def notify_new_assessment(aid):
    with conn() as c:
        a = c.execute('SELECT * FROM assessments WHERE id=?', (aid,)).fetchone()
    if not a or a['status'] != 'Published':
        return
    link = url_for('editor', aid=aid, _external=True)
    due = f"\nDue: {due_label(a['due_at'])}" if a['due_at'] else ''
    limit = f"\nTime limit: {a['time_limit']} minutes" if a['time_limit'] else ''
    for username in students():
        if a['batch_id'] in (None, user_batch(username)):
            notify(username, f'New assessment: {a["title"]}',
                   f'Hi {display_name(username)},\n\nA new assessment is available: {a["title"]}{due}{limit}\n\nOpen it here: {link}')


def snapshot_code(username, code, author, force=False):
    """Record the room code for playback, at most once every 3 seconds per room."""
    stamp = time.time()
    with _SNAPSHOT_LOCK:
        if not force and stamp - _SNAPSHOT_AT.get(username, 0) < 3:
            return
        _SNAPSHOT_AT[username] = stamp
    with conn() as c:
        last = c.execute('SELECT code FROM code_history WHERE username=? ORDER BY id DESC LIMIT 1', (username,)).fetchone()
        if last and last['code'] == code:
            return
        c.execute('INSERT INTO code_history(username,code,author,at) VALUES(?,?,?,?)', (username, code, author, now()))
        if secrets.randbelow(50) == 0:  # prune occasionally; keep the latest 1000 snapshots per room
            c.execute('DELETE FROM code_history WHERE username=? AND id NOT IN '
                      '(SELECT id FROM code_history WHERE username=? ORDER BY id DESC LIMIT 1000)', (username, username))


def code_tokens(code):
    """Tokenise source code for similarity checks, ignoring comments and whitespace."""
    code = re.sub(r'/\*.*?\*/', ' ', code or '', flags=re.S)
    code = re.sub(r'(#|//).*', ' ', code)
    return re.findall(r'[A-Za-z_]\w*|\d+|\S', code)


def similarity(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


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


def run(code, inp, language='python'):
    """Run a program with the classroom runner (NOT a security sandbox)."""
    if APP_ENV == 'production' and not RUNNER_ENABLED:
        return False, '', 'Code execution is disabled on this server. Set ENABLE_CODE_RUNNER=1 for a demo deployment.'
    return runner.run(code, inp, language)


def pick_language(value):
    return value if value in available_languages() else 'python'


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
        a = visible_assessments(c, me)
        s = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid WHERE username=? ORDER BY s.id DESC', (me,)).fetchall()
        best = {r['aid']: r['best'] for r in c.execute('SELECT aid, MAX(score) best FROM submissions WHERE username=? GROUP BY aid', (me,))}
        room = c.execute('SELECT * FROM practice_rooms WHERE username=?', (me,)).fetchone()
        qcount = c.execute('SELECT COUNT(*) FROM practice_questions WHERE assigned_to IN (?,?,?)', question_targets(me)).fetchone()[0]
        runs = c.execute('SELECT COUNT(*) FROM practice_runs WHERE username=?', (me,)).fetchone()[0]
        unread = c.execute("SELECT COUNT(*) FROM messages WHERE room=? AND role='mentor'", (me,)).fetchone()[0]
        earned = badge_status(c, me)
    solved = sum(1 for x in a if best.get(x['id']) == 100)
    closed = {x['id'] for x in a if is_closed(x)}
    return render_template('dashboard.html', assessments=a, submissions=s, best=best, room=room, closed=closed,
                           question_count=qcount, run_count=runs, mentor_messages=unread, solved=solved,
                           badges=BADGES, earned=earned)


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
                           total_submissions=total, help_rooms=help_rooms, online=online_students(),
                           batch_names=batch_names(), closed={x['id'] for x in a if is_closed(x)})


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
        due_at = request.form.get('due_at', '').strip()
        batch_id = request.form.get('batch_id', '')
        try:
            if not title or not desc:
                raise ValueError('Fill in the assessment title and problem statement.')
            if not cases(raw):
                raise ValueError('Add at least one test case in the format: input | expected output')
            try:
                time_limit = int(request.form.get('time_limit') or 0)
            except ValueError:
                raise ValueError('The time limit must be a whole number of minutes.')
            if not 0 <= time_limit <= 600:
                raise ValueError('The time limit must be between 0 and 600 minutes.')
            if due_at and not parse_due(due_at):
                raise ValueError('Enter a valid due date and time.')
            batch_id = int(batch_id) if batch_id.isdigit() and int(batch_id) in batch_names() else None
            if status not in ('Published', 'Draft'):
                status = 'Draft'
            with conn() as c:
                if aid:
                    c.execute('UPDATE assessments SET title=?,description=?,starter=?,sample_input=?,expected=?,cases=?,status=?,'
                              'due_at=?,time_limit=?,batch_id=? WHERE id=?',
                              (title, desc, starter, si, expected, raw, status, due_at, time_limit, batch_id, aid))
                    saved = aid
                else:
                    saved = c.execute('INSERT INTO assessments(title,description,starter,sample_input,expected,cases,status,created,'
                                      'due_at,time_limit,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                      (title, desc, starter, si, expected, raw, status, now(), due_at, time_limit, batch_id)).lastrowid
            log(('updated' if aid else 'created') + ' assessment: ' + title)
            if status == 'Published' and (not old or old['status'] != 'Published'):
                notify_new_assessment(saved)
            flash('Assessment saved successfully.', 'success')
            return redirect(url_for('mentor'))
        except ValueError as e:
            flash(str(e), 'error')
    return render_template('assessment_form.html', a=old, form=form, batches=batches())


@app.route('/assessment/<int:aid>/toggle', methods=['POST'])
@need('mentor')
def toggle(aid):
    with conn() as c:
        a = c.execute('SELECT status,title FROM assessments WHERE id=?', (aid,)).fetchone()
        if a:
            new = 'Draft' if a['status'] == 'Published' else 'Published'
            c.execute('UPDATE assessments SET status=? WHERE id=?', (new, aid))
            flash(f'"{a["title"]}" is now {"published" if new == "Published" else "a draft (hidden from students)"}.', 'success')
    if a and new == 'Published':
        notify_new_assessment(aid)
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
    me = session['username']
    with conn() as c:
        a = c.execute('SELECT * FROM assessments WHERE id=?', (aid,)).fetchone()
        best = c.execute('SELECT MAX(score) FROM submissions WHERE username=? AND aid=?', (me, aid)).fetchone()[0]
    if not can_see_assessment(a, me):
        flash('Assessment unavailable.', 'error')
        return redirect(url_for('dashboard'))
    if is_closed(a):
        flash(f'"{a["title"]}" closed on {due_label(a["due_at"])}. Submissions are no longer accepted.', 'error')
        return redirect(url_for('dashboard'))
    limit = (a['time_limit'] or 0) * 60
    stamp = time.time()
    with conn() as c:
        row = c.execute('SELECT started FROM attempt_starts WHERE username=? AND aid=?', (me, aid)).fetchone()
        expired = row and ((limit and stamp > row['started'] + limit + TIME_GRACE_SECONDS) or (not limit and stamp - row['started'] > 6 * 3600))
        if not row or expired:  # start a new attempt
            c.execute('INSERT OR REPLACE INTO attempt_starts(username,aid,started) VALUES(?,?,?)', (me, aid, stamp))
            started = stamp
        else:
            started = row['started']
    remaining = max(0, int(started + limit - stamp)) if limit else None
    due = parse_due(a['due_at'])
    if due and remaining is not None:  # the deadline can cut a timed attempt short
        remaining = min(remaining, max(0, int((due - local_now()).total_seconds())))
    try:
        tc = cases(a['cases'])
    except ValueError:
        tc = []
    # Only the first test case is shown to students; the rest are used for grading only.
    return render_template('editor.html', a=a, sample_case=tc[0] if tc else None,
                           hidden_count=max(len(tc) - 1, 0), best=best, remaining=remaining,
                           elapsed=int(stamp - started))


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
    ok, out, err = run(code, inp, pick_language(d.get('language')))
    return jsonify(ok=ok, output=out, error=err, ms=round((time.perf_counter() - started) * 1000))


@app.route('/assessment/<int:aid>/submit', methods=['POST'])
@need('student')
def submit(aid):
    me = session['username']
    with conn() as c:
        a = c.execute('SELECT * FROM assessments WHERE id=?', (aid,)).fetchone()
        start = c.execute('SELECT started FROM attempt_starts WHERE username=? AND aid=?', (me, aid)).fetchone()
    if not can_see_assessment(a, me):
        flash('Assessment is not available.', 'error')
        return redirect(url_for('dashboard'))
    due = parse_due(a['due_at'])
    if due and local_now() > due + timedelta(seconds=TIME_GRACE_SECONDS):
        flash(f'"{a["title"]}" closed on {due_label(a["due_at"])}. Your submission was not accepted.', 'error')
        return redirect(url_for('dashboard'))
    stamp = time.time()
    if a['time_limit'] and (not start or stamp > start['started'] + a['time_limit'] * 60 + TIME_GRACE_SECONDS):
        with conn() as c:
            c.execute('DELETE FROM attempt_starts WHERE username=? AND aid=?', (me, aid))
        flash('The time limit for this attempt has passed, so the submission was not accepted. Open the assessment to start a new attempt.', 'error')
        return redirect(url_for('dashboard'))
    code = request.form.get('code', '')
    language = pick_language(request.form.get('language'))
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
        ok, out, err = run(code, inp, language)
        yes = ok and outputs_match(out, exp)
        passed += int(yes)
        details.append({'n': i, 'pass': yes, 'input': inp, 'expected': exp, 'actual': out if ok else err})
    total = len(tc)
    score = round(passed * 100 / total) if total else 0
    duration = int(stamp - start['started']) if start else 0
    with conn() as c:
        before = badge_status(c, me)
        rid = c.execute('INSERT INTO submissions(username,aid,code,passed,total,score,details,submitted,language,duration) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (me, aid, code, passed, total, score, json.dumps(details), now(), language, duration)).lastrowid
        c.execute('DELETE FROM attempt_starts WHERE username=? AND aid=?', (me, aid))
        new_badges = badge_status(c, me) - before
    log(f'submitted assessment: {a["title"]} ({score}/100)')
    for key, name, _, _ in BADGES:
        if key in new_badges:
            flash(f'New badge earned: {name}', 'success')
    socketio.emit('mentor_event', {'kind': 'submission', 'username': me,
                                   'text': f'{display_name(me)} scored {score}/100 on "{a["title"]}"'}, to='mentors')
    socketio.emit('live_refresh', {'reason': 'submission', 'username': me, 'aid': aid}, to='mentors')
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
    batch = request.args.get('batch', '')
    members = set(students())
    if batch.isdigit():
        members = {u for u in members if user_batch(u) == int(batch)}
    with conn() as c:
        rows = c.execute('SELECT username,COUNT(*) attempts,MAX(score) best,ROUND(AVG(score)) average, '
                         'SUM(CASE WHEN score=100 THEN 1 ELSE 0 END) perfect FROM submissions GROUP BY username '
                         'ORDER BY average DESC, best DESC').fetchall()
        subs = c.execute('SELECT s.*,a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid ORDER BY s.id DESC').fetchall()
        practice = {r['username']: r['n'] for r in c.execute('SELECT username, COUNT(*) n FROM practice_runs GROUP BY username')}
        chats = {r['room']: r['n'] for r in c.execute('SELECT room, COUNT(*) n FROM messages GROUP BY room')}
    rows = [r for r in rows if r['username'] in members]
    subs = [r for r in subs if r['username'] in members]
    seen = {r['username'] for r in rows}
    inactive = [s for s in sorted(members) if s not in seen]
    return render_template('performance.html', rows=rows, subs=subs, practice=practice, chats=chats, inactive=inactive,
                           batches=batches(), batch=batch)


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
                socketio.emit('live_refresh', {'reason': 'signup', 'username': username}, to='mentors')
                notify(username, 'Welcome to CodeConnect', f'Hi {full_name},\n\nYour student account is ready. Username: {username}\n\nSign in at {url_for("index", _external=True)}')
                flash('Your account has been created.', 'success')
                return redirect(url_for('dashboard'))
        flash(error, 'error')
    return render_template('signup.html', form=form)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        ident = request.form.get('identifier', '').strip().lower()
        with conn() as c:
            user = c.execute('SELECT * FROM users WHERE (username=? OR lower(email)=?) AND active=1', (ident, ident)).fetchone()
        if user and user['email']:
            token = reset_serializer().dumps({'u': user['username'], 'h': user['password_hash'][-16:]})
            link = url_for('reset_password', token=token, _external=True)
            mailer.send(conn, now, user['email'], 'Reset your CodeConnect password',
                        f'Hi {user["full_name"]},\n\nUse this link to choose a new password. It expires in one hour.\n\n{link}\n\n'
                        'If you did not ask for this, you can ignore this email.\n\n- CodeConnect')
        flash('If an account with that username or email exists and has an email address, a reset link has been sent. '
              'If you do not receive it, ask your mentor to reset your password.', 'success')
        return redirect(url_for('forgot_password'))
    return render_template('forgot_password.html')


def reset_serializer():
    return URLSafeTimedSerializer(app.config['SECRET_KEY'], salt='password-reset')


@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    try:
        data = reset_serializer().loads(token, max_age=3600)
    except (BadSignature, SignatureExpired):
        data = None
    with conn() as c:
        user = c.execute('SELECT * FROM users WHERE username=? AND active=1', (data.get('u', ''),)).fetchone() if data else None
    if not user or user['password_hash'][-16:] != data.get('h'):
        flash('This password reset link is invalid or has expired. Request a new one.', 'error')
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        error = validate_password(request.form.get('password', ''), request.form.get('confirm', ''))
        if error:
            flash(error, 'error')
        else:
            with conn() as c:
                c.execute('UPDATE users SET password_hash=? WHERE username=?',
                          (generate_password_hash(request.form['password']), user['username']))
            flash('Your password has been changed. Sign in with your new password.', 'success')
            return redirect(url_for('index'))
    return render_template('reset_password.html', user=user)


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
        batch = request.form.get('batch_id', '')
        batch = int(batch) if batch.isdigit() and int(batch) in batch_names() else None
        if not full_name or not USERNAME_RE.match(username):
            flash('Enter a full name and a valid username (3-20 lowercase letters, numbers, dots or underscores).', 'error')
        elif email and not EMAIL_RE.match(email):
            flash('Enter a valid email address.', 'error')
        else:
            temp = new_temp_password()
            with conn() as c:
                if c.execute("SELECT 1 FROM users WHERE username=? OR (lower(email)=? AND ?<>'')", (username, email, email)).fetchone():
                    flash('An account with this username or email already exists.', 'error')
                    return redirect(url_for('manage_students'))
                c.execute('INSERT INTO users(username,full_name,email,password_hash,role,created,batch_id) VALUES(?,?,?,?,?,?,?)',
                          (username, full_name, email or None, generate_password_hash(temp), 'student', now(), batch))
                c.execute('INSERT OR IGNORE INTO practice_rooms(username,code,updated_by,updated,mentor_note) VALUES(?,?,?,?,?)',
                          (username, WELCOME_CODE, '', now(), ''))
            g.pop('user_map', None)
            log(f'created a student account for {username}')
            if email:
                notify(username, 'Your CodeConnect account',
                       f'Hi {full_name},\n\nYour mentor created a CodeConnect account for you.\n\nUsername: {username}\n'
                       f'Temporary password: {temp}\n\nSign in at {url_for("index", _external=True)} and change your password under Account settings.')
            flash(f'Account created for {full_name}. Username: {username} · Temporary password: {temp}', 'success')
        return redirect(url_for('manage_students'))
    with conn() as c:
        rows = c.execute(
            "SELECT u.*, (SELECT COUNT(*) FROM submissions s WHERE s.username=u.username) attempts, "
            "(SELECT ROUND(AVG(score)) FROM submissions s WHERE s.username=u.username) average "
            "FROM users u WHERE role='student' ORDER BY active DESC, full_name").fetchall()
    return render_template('students.html', rows=rows, join_code=setting('join_code'), online=online_students(),
                           batches=batches())


@app.route('/students/<username>/reset-password', methods=['POST'])
@need('mentor')
def reset_student_password(username):
    if not is_student(username):
        abort(404)
    temp = new_temp_password()
    with conn() as c:
        c.execute('UPDATE users SET password_hash=? WHERE username=?', (generate_password_hash(temp), username))
    log(f'reset the password for {username}')
    notify(username, 'Your CodeConnect password was reset',
           f'Hi {display_name(username)},\n\nYour mentor reset your password.\n\nTemporary password: {temp}\n\n'
           f'Sign in at {url_for("index", _external=True)} and choose a new password under Account settings.')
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
        questions = c.execute('SELECT * FROM practice_questions WHERE assigned_to IN (?,?,?) ORDER BY id', question_targets(username)).fetchall()
        runs = c.execute('SELECT * FROM practice_runs WHERE username=? ORDER BY id DESC LIMIT 8', (username,)).fetchall()
        comments = c.execute('SELECT * FROM line_comments WHERE room=? ORDER BY resolved, id DESC LIMIT 100', (username,)).fetchall()
    return render_template('practice.html', room=room, messages=list(reversed(msgs)), questions=questions, runs=runs, is_mentor=is_mentor,
                           examples=CODE_EXAMPLES, comments=comments, room_language=pick_language(room['language']))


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
    snapshot_code(username, code, session['username'], force=True)
    socketio.emit('room_preview', {'username': username, 'code': code, 'by': session['username'], 'updated': stamp}, to='mentors')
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
    if note:
        notify(username, 'New feedback from your mentor',
               f'Hi {display_name(username)},\n\nYour mentor left feedback in your practice room:\n\n{note}\n\n'
               f'Open your practice room: {url_for("practice_room", username=username, _external=True)}')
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
        return jsonify(ok=False, output='', error='Please enter code first.'), 400
    started = time.perf_counter()
    ok, out, err = run(code, inp, pick_language(data.get('language')))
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
    names = batch_names()
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        desc = request.form.get('description', '').strip()
        assigned = request.form.get('assigned_to', 'all')
        starter = request.form.get('starter', '')
        if assigned.startswith('batch:'):
            batch_id = assigned[6:]
            if not (batch_id.isdigit() and int(batch_id) in names):
                assigned = 'all'
        elif assigned != 'all' and not is_student(assigned):
            assigned = 'all'
        if not title or not desc:
            flash('Enter a question title and description.', 'error')
        else:
            with conn() as c:
                c.execute('INSERT INTO practice_questions(title,description,starter,sample_input,expected,assigned_to,created_by,created) VALUES(?,?,?,?,?,?,?,?)',
                          (title, desc, starter, request.form.get('sample_input', ''), request.form.get('expected', ''), assigned, session['username'], now()))
            if assigned == 'all':
                targets = students()
            elif assigned.startswith('batch:'):
                targets = [u for u in students() if user_batch(u) == int(assigned[6:])]
            else:
                targets = [assigned]
            for st in targets:
                socketio.emit('question_assigned', {'title': title}, to='practice:' + st)
                socketio.emit('student_event', {'text': f'New practice question: {title}'}, to='user:' + st)
            flash('Practice question assigned successfully.', 'success')
            return redirect(url_for('practice_manage'))
    with conn() as c:
        qs = c.execute('SELECT * FROM practice_questions ORDER BY id').fetchall()
    return render_template('practice_manage.html', questions=qs, batches=batches(), batch_names=names)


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


# ---------------------------------------------------------------- Integrity: similarity check
@app.route('/assessment/<int:aid>/similarity')
@need('mentor')
def similarity_report(aid):
    with conn() as c:
        a = c.execute('SELECT * FROM assessments WHERE id=?', (aid,)).fetchone()
        if not a:
            abort(404)
        subs = c.execute('SELECT * FROM submissions WHERE aid=? ORDER BY score DESC, id DESC', (aid,)).fetchall()
    latest = {}
    for sub in subs:  # each student's best (then most recent) submission
        latest.setdefault(sub['username'], sub)
    entries = [(u, sub, code_tokens(sub['code'])) for u, sub in latest.items()]
    starter = code_tokens(a['starter'])
    pairs = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            (u1, s1, t1), (u2, s2, t2) = entries[i], entries[j]
            score = round(similarity(t1, t2) * 100)
            if score >= 50:
                pairs.append({'a': u1, 'b': u2, 'ra': s1['id'], 'rb': s2['id'], 'score': score,
                              'same_language': (s1['language'] or 'python') == (s2['language'] or 'python')})
    pairs.sort(key=lambda p: -p['score'])
    starter_matches = [u for u, _, t in entries if starter and similarity(t, starter) >= 0.9]
    return render_template('similarity.html', a=a, pairs=pairs, checked=len(entries), starter_matches=starter_matches)


# ---------------------------------------------------------------- Leaderboard and badges
def leaderboard_rows(members):
    with conn() as c:
        best = c.execute('SELECT username, aid, MAX(score) best FROM submissions GROUP BY username, aid').fetchall()
        runs = {r['username']: r['n'] for r in c.execute('SELECT username, COUNT(*) n FROM practice_runs GROUP BY username')}
        badges_by_user = {u: badge_status(c, u) for u in members}
    points, solved = {}, {}
    for r in best:
        if r['username'] in members:
            points[r['username']] = points.get(r['username'], 0) + (r['best'] or 0)
            solved[r['username']] = solved.get(r['username'], 0) + (1 if r['best'] == 100 else 0)
    rows = [{'username': u, 'points': points.get(u, 0), 'solved': solved.get(u, 0), 'runs': runs.get(u, 0),
             'badges': badges_by_user[u]} for u in members]
    rows.sort(key=lambda r: (-r['points'], -r['solved'], -len(r['badges']), display_name(r['username'])))
    rank = 0
    for i, r in enumerate(rows):
        if i == 0 or (r['points'], r['solved']) != (rows[i - 1]['points'], rows[i - 1]['solved']):
            rank = i + 1
        r['rank'] = rank
    return rows


@app.route('/leaderboard')
@need()
def leaderboard():
    batch = request.args.get('batch', '')
    if session['role'] == 'student':  # students compare themselves with their own batch
        mine = user_batch(session['username'])
        batch = str(mine) if mine else ''
    members = [u for u in students() if not batch.isdigit() or user_batch(u) == int(batch)]
    return render_template('leaderboard.html', rows=leaderboard_rows(members), badges=BADGES, batches=batches(),
                           batch=batch, batch_names=batch_names())


# ---------------------------------------------------------------- Reports and exports
def student_report(username):
    with conn() as c:
        assessments = visible_assessments(c, username, published_only=False)
        subs = c.execute('SELECT * FROM submissions WHERE username=? ORDER BY id', (username,)).fetchall()
        runs = c.execute('SELECT COUNT(*) FROM practice_runs WHERE username=?', (username,)).fetchone()[0]
        messages = c.execute('SELECT COUNT(*) FROM messages WHERE room=? AND username=?', (username, username)).fetchone()[0]
        earned = badge_status(c, username)
    rows = []
    for a in assessments:
        mine = [s for s in subs if s['aid'] == a['id']]
        if a['status'] != 'Published' and not mine:
            continue
        best = max(mine, key=lambda s: s['score']) if mine else None
        rows.append({'title': a['title'], 'attempts': len(mine), 'best': best['score'] if best else None,
                     'language': LANGUAGES.get(best['language'] or 'python', {}).get('label', '') if best else '',
                     'last': mine[-1]['submitted'] if mine else '', 'rid': best['id'] if best else None})
    attempted = [r for r in rows if r['attempts']]
    summary = {'assigned': len(rows), 'attempted': len(attempted),
               'solved': sum(1 for r in rows if r['best'] == 100),
               'average': round(sum(r['best'] for r in attempted) / len(attempted)) if attempted else None,
               'submissions': len(subs), 'runs': runs, 'messages': messages}
    return rows, summary, earned


@app.route('/report')
@need('student')
def my_report():
    return render_report(session['username'])


@app.route('/students/<username>/report')
@need('mentor')
def mentor_student_report(username):
    if not is_student(username):
        abort(404)
    return render_report(username)


def render_report(username):
    rows, summary, earned = student_report(username)
    return render_template('report.html', student=user_map()[username], rows=rows, summary=summary, earned=earned,
                           badges=BADGES, batch_names=batch_names(), generated=now())


def csv_response(filename, header, rows):
    buf = io.StringIO()
    buf.write('﻿')  # byte order mark so Excel opens the file as UTF-8
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    return Response(buf.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"'})


@app.route('/performance/export.csv')
@need('mentor')
def export_students_csv():
    batch = request.args.get('batch', '')
    names = batch_names()
    members = [u for u in students(include_inactive=True) if not batch.isdigit() or user_batch(u) == int(batch)]
    lb = {r['username']: r for r in leaderboard_rows(members)}
    out = []
    for u in members:
        _, summary, earned = student_report(u)
        user = user_map()[u]
        out.append([user['full_name'], u, user['email'] or '', names.get(user['batch_id'], ''),
                    'Active' if user['active'] else 'Deactivated', summary['assigned'], summary['attempted'],
                    summary['solved'], summary['average'] if summary['average'] is not None else '',
                    lb[u]['points'], lb[u]['rank'], summary['runs'], len(earned), user['last_login'] or ''])
    return csv_response('codeconnect-students.csv',
                        ['Name', 'Username', 'Email', 'Batch', 'Status', 'Assessments assigned', 'Attempted', 'Solved',
                         'Average best score', 'Points', 'Rank', 'Practice runs', 'Badges', 'Last sign-in'], out)


@app.route('/performance/submissions.csv')
@need('mentor')
def export_submissions_csv():
    with conn() as c:
        subs = c.execute('SELECT s.*, a.title FROM submissions s LEFT JOIN assessments a ON a.id=s.aid ORDER BY s.id').fetchall()
    out = [[s['submitted'], display_name(s['username']), s['username'], s['title'] or 'Deleted assessment',
            LANGUAGES.get(s['language'] or 'python', {}).get('label', ''), s['passed'], s['total'], s['score'],
            s['duration'] or ''] for s in subs]
    return csv_response('codeconnect-submissions.csv',
                        ['Submitted', 'Student', 'Username', 'Assessment', 'Language', 'Tests passed', 'Total tests',
                         'Score', 'Time taken (seconds)'], out)


# ---------------------------------------------------------------- Batches
@app.route('/students/batches', methods=['POST'])
@need('mentor')
def create_batch():
    name = request.form.get('name', '').strip()[:60]
    if not name:
        flash('Enter a batch name.', 'error')
    else:
        try:
            with conn() as c:
                c.execute('INSERT INTO batches(name,created) VALUES(?,?)', (name, now()))
            flash(f'Batch "{name}" created.', 'success')
        except sqlite3.IntegrityError:
            flash('A batch with that name already exists.', 'error')
    return redirect(url_for('manage_students'))


@app.route('/students/batches/<int:bid>/delete', methods=['POST'])
@need('mentor')
def delete_batch(bid):
    with conn() as c:
        c.execute('UPDATE users SET batch_id=NULL WHERE batch_id=?', (bid,))
        c.execute('UPDATE assessments SET batch_id=NULL WHERE batch_id=?', (bid,))
        c.execute("UPDATE practice_questions SET assigned_to='all' WHERE assigned_to=?", (f'batch:{bid}',))
        c.execute('DELETE FROM batches WHERE id=?', (bid,))
    flash('Batch deleted. Its students and assessments are now unassigned.', 'success')
    return redirect(url_for('manage_students'))


@app.route('/students/<username>/batch', methods=['POST'])
@need('mentor')
def set_student_batch(username):
    if not is_student(username):
        abort(404)
    batch = request.form.get('batch_id', '')
    batch = int(batch) if batch.isdigit() and int(batch) in batch_names() else None
    with conn() as c:
        c.execute('UPDATE users SET batch_id=? WHERE username=?', (batch, username))
    flash(f'{display_name(username)} moved to {batch_names().get(batch, "no batch")}.', 'success')
    return redirect(url_for('manage_students'))


# ---------------------------------------------------------------- Mentor live view
@app.route('/practice/live')
@need('mentor')
def practice_live():
    with conn() as c:
        rooms = {r['username']: r for r in c.execute('SELECT * FROM practice_rooms')}
    tiles = [{'username': u, 'room': rooms.get(u)} for u in students()]
    return render_template('practice_live.html', tiles=tiles, online=online_students(), batch_names=batch_names())


# ---------------------------------------------------------------- Code playback
@app.route('/practice/<username>/playback')
@need()
def practice_playback(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403 if is_student(username) else 404)
    with conn() as c:
        room = c.execute('SELECT * FROM practice_rooms WHERE username=?', (username,)).fetchone()
    return render_template('practice_playback.html', username=username, room=room)


@app.route('/api/practice/<username>/history')
@need()
def practice_history_api(username):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    with conn() as c:
        rows = c.execute('SELECT * FROM (SELECT * FROM code_history WHERE username=? ORDER BY id DESC LIMIT 1000) ORDER BY id',
                         (username,)).fetchall()
        room = c.execute('SELECT code, updated_by, updated FROM practice_rooms WHERE username=?', (username,)).fetchone()
    frames = [{'code': r['code'], 'by': r['author'], 'name': display_name(r['author']), 'at': r['at']} for r in rows]
    if room and (not frames or frames[-1]['code'] != room['code']):
        frames.append({'code': room['code'], 'by': room['updated_by'], 'name': display_name(room['updated_by']) if room['updated_by'] else '',
                       'at': room['updated']})
    return jsonify(frames=frames)


# ---------------------------------------------------------------- Line comments
def comment_payload(row):
    return {'id': row['id'], 'line': row['line'], 'line_text': row['line_text'], 'body': row['body'],
            'author': row['author'], 'name': display_name(row['author']), 'created': row['created'], 'resolved': row['resolved']}


@app.route('/practice/<username>/comments', methods=['POST'])
@need('mentor')
def add_line_comment(username):
    username = username.lower()
    if not is_student(username):
        abort(404)
    data = request.get_json(silent=True) or request.form
    body = str(data.get('body', '')).strip()[:1000]
    try:
        line = int(data.get('line', 0))
    except (TypeError, ValueError):
        line = 0
    if not body or line < 1:
        return jsonify(ok=False, error='Choose a line and write a comment.'), 400
    with conn() as c:
        cid = c.execute('INSERT INTO line_comments(room,line,line_text,body,author,created) VALUES(?,?,?,?,?,?)',
                        (username, line, str(data.get('line_text', ''))[:200], body, session['username'], now())).lastrowid
        row = c.execute('SELECT * FROM line_comments WHERE id=?', (cid,)).fetchone()
    payload = comment_payload(row)
    socketio.emit('line_comment', payload, to='practice:' + username)
    socketio.emit('student_event', {'text': f'Your mentor commented on line {line}.'}, to='user:' + username)
    return jsonify(ok=True, comment=payload)


@app.route('/practice/<username>/comments/<int:cid>/resolve', methods=['POST'])
@need()
def resolve_line_comment(username, cid):
    username = username.lower()
    if not can_access_room(username):
        abort(403)
    with conn() as c:
        c.execute('UPDATE line_comments SET resolved=1 WHERE id=? AND room=?', (cid, username))
    socketio.emit('line_comment_resolved', {'id': cid}, to='practice:' + username)
    return jsonify(ok=True)


# ---------------------------------------------------------------- Email log
@app.route('/emails')
@need('mentor')
def email_log():
    with conn() as c:
        rows = c.execute('SELECT * FROM emails ORDER BY id DESC LIMIT 200').fetchall()
    return render_template('emails.html', rows=rows, smtp=mailer.configured())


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
    socketio.emit('room_preview', {'username': username, 'code': code, 'by': session['username'], 'updated': stamp}, to='mentors')
    snapshot_code(username, code, session['username'])
    return {'ok': True, 'updated': stamp}


@socketio.on('practice_language')
def socket_practice_language(data):
    data = data or {}
    username = str(data.get('username', '')).lower()
    language = data.get('language')
    if not can_access_room(username) or language not in available_languages():
        return {'ok': False}
    with conn() as c:
        c.execute('UPDATE practice_rooms SET language=? WHERE username=?', (language, username))
    emit('practice_language', {'language': language, 'by': session['username']}, to='practice:' + username, include_self=False)
    socketio.emit('room_preview', {'username': username, 'language': language}, to='mentors')
    return {'ok': True}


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
