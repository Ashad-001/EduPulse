# EduPulse — Primary research submission | Award Edition

Git revision e5a8e5957d09360b6568edc47456d76b3754d354. The inherited frontend manifest uses version 1.0.0 in both releases. Use the Git revision and edition to distinguish them.

## Install in a clean folder

Use a short local path on Windows, Python 3.12, Node 22 and npm 10. Open PowerShell in the extracted root. Use a fresh directory per edition. The dependency install requires access to package registries. A compatible mysqlclient wheel or its native build prerequisites may be required even though the preview uses SQLite.

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r .\source\backend\requirements.txt
    Push-Location .\source\frontend
    npm ci
    Pop-Location

The supplied reviewer_settings.py is the working local configuration template. No private environment file is needed. Leave the in-memory database and generated signing values in place. Never point this review copy at a live database. Use the following commands instead of the inherited default development shortcuts.

## 2. Start the standalone reviewer preview

First, optionally verify its three role journeys without a listener:

    .\.venv\Scripts\python.exe .\reviewer_start.py --check

Then run the API by itself on loopback:

    .\.venv\Scripts\python.exe .\reviewer_start.py

Choose and confirm distinct temporary passwords at its masked prompts. These work only for the current reviewer process. Stop if port 18074 is already in use. In a second console, from the archive root:

    cd .\source\frontend
    node .\node_modules\vite\bin\vite.js --config ..\..\vite.reviewer.config.mjs --mode award

Open http://127.0.0.1:15274/login. The UI binds only to loopback and fails if that port is occupied. Sign out before switching roles or use separate browser profiles.

| Role | Fictional username | Suggested tour |
| --- | --- | --- |
| Institutional administrator | award-sem-admin | Inspect the institution overview and fictional source status |
| Teacher | award-sem-teacher-1 | Open the assigned calculus course and a learner's evidence report |
| Student | award-sem-student-21 | Inspect own released results, personal scenarios and academic schedule |

Use Ctrl+C in both consoles to close the preview. The single-process reviewer database is memory-only. A restart regenerates the fixture and asks for new local passwords. There is no durable result or release state. The preview is for role and source inspection. It deliberately leaves authenticated synchronization, Moodle transfer, live model inference, persistent review windows and paper publication disabled. Its optional --check command exercises the normal server-side session endpoints and does not contact a live application.


## Research boundary

This is the evaluated Award application source. The supplementary reviewer runner builds a temporary SQLite schema from the models and loads the fictional semester in source/award-fixtures. The original MySQL 8.0.44 evaluation environment, persistent state and external services are not recreated. No subsequent V3 features are included.

## Archive scope

The application backend, database migrations, frontend, lockfile and fictional fixtures are under source. The isolated test settings generate a fresh key instead of bundling a static test constant. Application logic is unchanged. Operator-specific deployment, unrelated legacy seed scripts, full regression suites, private records, generated outputs, installed packages and Git history are excluded. This is a source review copy. Local changes disappear when the temporary database closes. 

