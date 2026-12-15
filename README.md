# CodeConnect

Real-time collaborative coding and assessment platform for training institutes.

> **Problem statement.** Training institutes lack an integrated platform for conducting coding
> assessments and enabling real-time collaboration between students and mentors.

CodeConnect gives every student a private live Python workspace that a mentor can join, and
grades coding assessments automatically against hidden test cases.

## Features

**Practice rooms (real time)**
- Shared editor for Python, JavaScript, C and Java with syntax highlighting; edits sync live and non-overlapping
  concurrent edits are merged.
- Presence indicator, room chat with typing indicator, and a shared run console.
- Help requests: students request help from their room and mentors are notified on any page.
- Mentor feedback and newly assigned questions are pushed to the student immediately.
- Mentor live view of every student's code, line-by-line comments, and code playback.

**Assessments**
- Mentors create, edit, publish and delete assessments.
- Automatic grading; students see one sample test case, the remaining cases stay hidden.
- Sample check before submission, auto-saved drafts and a per-attempt timer.
- Optional due date and time limit with a countdown and automatic submission.
- Assessments can target one batch of students.
- Similarity report that flags pairs of submissions with closely matching code.

**Reporting**
- Student dashboard with scores and practice activity.
- Mentor overview: online students, open help requests, assessment statistics, activity log.
- Performance report: ranking, average scores, practice and chat activity, all submissions,
  filter by batch and export to CSV (opens in Excel).
- Per-student report that can be printed or saved as PDF.
- Leaderboard and eight achievement badges.
- Email notifications (account details, new assessments, mentor notes, password reset links);
  every message is listed in the mentor's email log.

**Platform**
- Role-based access, hashed passwords, CSRF protection, same-origin WebSocket policy,
  login throttling and security headers.
- Light and dark themes, responsive layout, keyboard shortcuts.
- No external CDN dependencies; works on an offline network.

## Tech stack

| Layer     | Technology                                    |
|-----------|-----------------------------------------------|
| Backend   | Python 3.12+, Flask 3, Flask-SocketIO, Flask-WTF |
| Realtime  | Socket.IO (WebSocket with polling fallback)   |
| Database  | SQLite (WAL mode)                             |
| Frontend  | Server-rendered Jinja templates, vanilla JS, CodeMirror 5 |
| Server    | Gunicorn (gthread worker)                     |

## Project structure

```
codeconnect/
├── app.py                 Application, routes and Socket.IO events
├── templates/             Jinja templates (base layout, pages, macros, icons)
├── static/
│   ├── css/app.css        Stylesheet (light and dark themes)
│   ├── js/app.js          Shared client code (theme, toasts, editor, live notifications)
│   ├── js/room.js         Practice room client (sync, chat, presence, help requests)
│   └── vendor/            Socket.IO client and CodeMirror
├── tests/test_app.py      Integration tests
├── requirements.txt
├── Dockerfile, docker-compose.yml
└── render.yaml            Render deployment blueprint
```

## Getting started

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>.

### Accounts

The first start creates the database with a mentor account:

| Username | Initial password |
|----------|------------------|
| `mentor` | `mentor123` (set with `CODECONNECT_MENTOR_PASSWORD`) |

Change the password after the first sign-in under **Account settings**.

Students get access in two ways:

- **Self sign-up.** The mentor shares the join code shown on the **Students** page. Students
  open **Create account** and enter their details and the code. A new code can be generated at
  any time, and the old one stops working straight away.
- **Created by the mentor.** On the **Students** page the mentor enters a name and username,
  and the app generates a temporary password. The same page can reset passwords and
  deactivate or reactivate accounts.

In development, five sample students are also created (`kavya`, `priyanka`, `maleha`, `saniya`,
`vinay`, password `student123`) so the dashboards have data. Set `SEED_DEMO_STUDENTS=0` to
start with no students.

To try the real-time features on one machine, sign in as a student in one browser window and
as the mentor in a private window.

### Built-in questions

The first start adds 6 assessments and 6 practice questions (see `content.py`). Their starter
code is the model answer, marked **Answer included** in the mentor views. To hide an answer
from students:

- Assessments: **Overview → Edit**, clear the starter code and save.
- Practice questions: **Questions → Remove answer**.

## Tests

```bash
python -m pytest -q
```

## Deployment

### Render

1. Push the repository to GitHub.
2. In Render, choose **New → Blueprint** and select the repository. `render.yaml` configures
   the build, the start command, a generated secret key and the health check.
3. Apply. The application is served at `https://<service>.onrender.com`.

The blueprint uses the Docker runtime so the image includes `gcc`, a JDK and Node.js for
C, Java and JavaScript. Only languages whose tools are installed are offered to users.

On the free plan the service sleeps when idle and the filesystem is ephemeral, so the SQLite
database is reset on redeploy. Attach a persistent disk and set `CODECONNECT_DB` to keep data.

### Docker

```bash
cp .env.example .env        # set strong, unique values
docker compose up --build -d
```

## Configuration

| Variable                      | Description                                          |
|-------------------------------|------------------------------------------------------|
| `APP_ENV`                     | `production` enables production checks               |
| `CODECONNECT_SECRET`          | Session signing key (required in production)         |
| `CODECONNECT_MENTOR_PASSWORD` | Initial mentor password (first start only)           |
| `SEED_DEMO_STUDENTS`          | `1` creates five sample students on first start      |
| `CODECONNECT_DEMO_PASSWORD`   | Password for the sample students                     |
| `CODECONNECT_DB`              | SQLite database path                                 |
| `COOKIE_SECURE`               | `1` when served over HTTPS                           |
| `TRUST_PROXY`                 | `1` behind a reverse proxy (Render, Nginx)           |
| `ENABLE_CODE_RUNNER`          | `1` allows code execution when `APP_ENV=production`  |
| `APP_TIMEZONE`                | Time zone for due dates (default `Asia/Kolkata`)     |
| `SMTP_HOST`, `SMTP_PORT`      | Mail server for notifications (port default `587`)   |
| `SMTP_USER`, `SMTP_PASSWORD`  | Mail server login                                    |
| `SMTP_FROM`, `SMTP_SSL`       | Sender address; `SMTP_SSL=1` for implicit TLS (465)  |

## Security notes

The built-in code runner applies a time limit, an empty working directory, a minimal
environment and (on Linux) CPU, memory, file-size and process limits. It is not a complete
sandbox. For public deployments, run submissions in a separate isolated execution service.

SQLite with a single Gunicorn worker is intended for a single-server deployment. Scaling out
requires PostgreSQL and a Socket.IO message queue such as Redis.
