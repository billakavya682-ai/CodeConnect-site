CODECONNECT - Real-Time Collaborative Coding & Assessment Platform
Capstone Project 09
===================================================================

PROBLEM STATEMENT
Training institutes lack an integrated platform for conducting coding
assessments and enabling real-time collaboration between students and mentors.

FEATURES
--------
Live collaboration (Socket.IO)
* Private live practice room for every student; the mentor can join any room.
* Shared Python editor (syntax highlighting, line numbers, bracket matching)
  that syncs as you type and merges edits made by two people in different
  parts of the code.
* Live presence (who is in the room) and chat typing indicator.
* Real-time room chat, private to the student and the mentor.
* Shared run console: everyone in the room sees each run's output and timing.
* Raise-hand help requests: mentors get an instant alert on any page, and the
  student's room card is highlighted.
* Mentor feedback and new practice questions are pushed to the student live.

Assessments
* Mentor creates, edits, publishes/unpublishes and deletes assessments.
* Auto-grading against test cases. Students see only the first (sample) case;
  the rest stay hidden, so answers can't be hard-coded.
* "Check sample test" before submitting, auto-saved drafts, attempt timer.
* Result page with score ring and per-test pass/fail.

Analytics
* Student dashboard: solved count, personal best, practice stats.
* Mentor dashboard: online students, help queue, assessment stats, activity.
* Performance page: leaderboard, average-score chart, practice and chat
  activity, searchable list of all submissions.

UI: responsive layout (desktop and mobile), dark mode, toast notifications,
keyboard shortcuts (Ctrl+Enter run, Ctrl+S save, Ctrl+/ comment).
All JavaScript libraries are stored locally in static/vendor, so the app also
works in a lab with no internet connection.

RUN LOCALLY (WINDOWS / VS CODE)
-------------------------------
1. Open the CodeConnect_80_Percent_Fixed folder in VS Code and open a terminal.
2. py -m venv .venv
   .venv\Scripts\activate
3. py -m pip install -r requirements.txt
4. py app.py
5. Open http://127.0.0.1:5000
To test live collaboration on one computer, open a normal window (student) and
a private/incognito window (mentor).

DEMO LOGINS
-----------
Mentor:   mentor / mentor123
Students: kavya, priyanka, maleha, saniya, vinay / student123
On the login page you can click a name to fill these in.

RUN TESTS
---------
py -m pytest -q        (17 integration tests)

DEPLOY ON RENDER (FREE, HTTPS, WEBSOCKETS)
------------------------------------------
1. Create a GitHub repository and push this folder to it.
   (.gitignore already leaves out the database, .env and the PDF/DOCX files.)
2. Go to https://render.com, sign in with GitHub, then choose
   New + > Blueprint and select the repository. render.yaml sets up everything:
   gunicorn with threads, HTTPS cookies, a generated secret key and a health check.
3. Click Apply. After the build, the site is live at
   https://codeconnect-XXXX.onrender.com
Notes for the free plan:
* The app sleeps after about 15 minutes idle; the first visit then takes ~30-50 s.
* The disk is temporary: the SQLite data resets when the service restarts or
  redeploys. For permanent data, add a Render persistent disk at /data and set
  CODECONNECT_DB=/data/codeconnect.db (paid plan), or use Docker below.

DOCKER (ANY VPS)
----------------
1. Copy .env.example to .env and set strong unique values.
2. docker compose up --build -d
3. Check http://localhost:5000/healthz

ENVIRONMENT VARIABLES
---------------------
APP_ENV=production            enables production checks
CODECONNECT_SECRET            long random secret (required in production)
CODECONNECT_DEMO_PASSWORD     student password
CODECONNECT_MENTOR_PASSWORD   mentor password
COOKIE_SECURE=1               only when served over HTTPS
TRUST_PROXY=1                 behind Render/Nginx (correct client IP and https)
SHOW_DEMO_ACCOUNTS=1          show the click-to-fill demo logins on the sign-in page
ENABLE_CODE_RUNNER=1          allow running Python in production (see warning)
CODECONNECT_DB                path of the SQLite database file

SECURITY NOTES
--------------
* Passwords are hashed, every form and API call is CSRF-protected, pages and
  socket events are role-checked, and live connections from other websites are
  rejected.
* The Python runner uses a time limit, an empty temporary folder, a minimal
  environment and (on Linux) CPU, memory, file and process limits. It is still
  NOT a full sandbox. ENABLE_CODE_RUNNER=1 is fine for a classroom demo, but for
  real public use run code in a separate isolated container service.
* SQLite and one gunicorn worker suit a single server. To run many servers, use
  PostgreSQL plus a Redis message queue for Socket.IO.
