# CodeConnect

Real-time collaborative coding and assessment platform for training institutes.

> **Problem statement.** Training institutes lack an integrated platform for conducting coding
> assessments and enabling real-time collaboration between students and mentors.

CodeConnect gives every student a private live Python workspace that a mentor can join, and
grades coding assessments automatically against hidden test cases.

## Features

**Practice rooms (real time)**
- Shared Python editor with syntax highlighting; edits sync live and non-overlapping
  concurrent edits are merged.
- Presence indicator, room chat with typing indicator, and a shared run console.
- Help requests: students request help from their room and mentors are notified on any page.
- Mentor feedback and newly assigned questions are pushed to the student immediately.

**Assessments**
- Mentors create, edit, publish and delete assessments.
- Automatic grading; students see one sample test case, the remaining cases stay hidden.
- Sample check before submission, auto-saved drafts and a per-attempt timer.

**Reporting**
- Student dashboard with scores and practice activity.
- Mentor overview: online students, open help requests, assessment statistics, activity log.
- Performance report: ranking, average scores, practice and chat activity, all submissions.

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

### Demo accounts

| Role    | Username                                   | Password     |
|---------|--------------------------------------------|--------------|
| Mentor  | `mentor`                                   | `mentor123`  |
| Student | `kavya`, `priyanka`, `maleha`, `saniya`, `vinay` | `student123` |

To try the real-time features on one machine, sign in as a student in one browser window and
as the mentor in a private window.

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
| `CODECONNECT_DEMO_PASSWORD`   | Password for the student accounts                    |
| `CODECONNECT_MENTOR_PASSWORD` | Password for the mentor account                      |
| `CODECONNECT_DB`              | SQLite database path                                 |
| `COOKIE_SECURE`               | `1` when served over HTTPS                           |
| `TRUST_PROXY`                 | `1` behind a reverse proxy (Render, Nginx)           |
| `SHOW_DEMO_ACCOUNTS`          | `1` lists demo accounts on the sign-in page          |
| `ENABLE_CODE_RUNNER`          | `1` allows code execution when `APP_ENV=production`  |

## Security notes

The built-in code runner applies a time limit, an empty working directory, a minimal
environment and (on Linux) CPU, memory, file-size and process limits. It is not a complete
sandbox. For public deployments, run submissions in a separate isolated execution service.

SQLite with a single Gunicorn worker is intended for a single-server deployment. Scaling out
requires PostgreSQL and a Socket.IO message queue such as Redis.
