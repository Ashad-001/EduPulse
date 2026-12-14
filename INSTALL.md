# EduPulse — Supplementary V3 | EP-030D Synthetic Semester

Git revision 1d121067d8d0fc431164c8f8df6be1cc64bc987c. The inherited frontend manifest uses version 1.0.0 in both releases. Use the Git revision and edition to distinguish them.

## Install in a clean folder

Use a short local path on Windows, Python 3.12, Node 22 and npm 10. Open PowerShell in the extracted root. Use a fresh directory per edition. The dependency install requires access to package registries. A compatible mysqlclient wheel or its native build prerequisites may be required even though the preview uses SQLite.

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r .\source\backend\requirements.txt
    Push-Location .\source\frontend
    npm ci
    Pop-Location

The supplied reviewer_settings.py is the working local configuration template. No private environment file is needed. Leave the in-memory database and generated signing values in place. Never point this review copy at a live database. Use the following commands instead of the inherited default development shortcuts.

## Run the supplementary demo

Use Windows PowerShell 5.1 with local script execution allowed by your existing policy. Leave ports 18061 and 15361 free. The Python entry point runs migrations in memory, creates the synthetic semester and launches a Vite production preview. Wait for the frontend to finish building.

    .\.venv\Scripts\python.exe .\source\.rehearsal\serve-ep030c-synthetic.py

Open http://127.0.0.1:15361/login. In a second Windows PowerShell window at the extracted root, run one of these commands privately to view newly generated local credentials. Do not screen-share that dialog.

    .\source\.rehearsal\Open-EP030CSynthetic.ps1 -Role administrator -Manual
    .\source\.rehearsal\Open-EP030CSynthetic.ps1 -Role teacher -Manual
    .\source\.rehearsal\Open-EP030CSynthetic.ps1 -Role student -Manual

For optional automatic sign-in, install Microsoft Edge and run npm install at the archive root to install the separate Playwright Core dependency. Omit -Manual from the selected command. Use a separate browser profile per role or sign out before switching. Ctrl+C ends the preview. The local Windows account protects runtime-only login bundles with DPAPI under %LOCALAPPDATA%\\EduPulse-V3-Standalone-Review. New runs regenerate them.

## Scope and provenance

This is subsequent development outside the thesis evaluation. Start with the teacher's course and support comparison, then the student's goals and GPA history. The active synthetic inputs are the server script, ep030d_support_fixture.py, dev/ep024/seed_mixed.py and dev/ep026/simulated_sis.py under source. The SIS response is supplied locally in this scenario. No live SIS, eMada or Moodle connection is implied. The managed Moodle plugin source is separate. The Award data files are retained as reference fixtures. Live AI requires an optional compatible local Ollama installation and the pinned Qwen3 4B model. Model files are excluded.

Four presentation files reflect local post-commit changes for administrator access, login and browser startup (Open-EP030CSynthetic.ps1, open-ep030c-synthetic.mjs and both serve-ep030c-synthetic files). Packaging resolves settings and Playwright locally and isolates the DPAPI directory. Use the direct Python entry point above instead of the original machine-specific startup wrapper.

## Archive scope

The application backend, database migrations, frontend, lockfile and fictional fixtures are under source. The isolated test settings generate a fresh key instead of bundling a static test constant. Application logic is unchanged. Operator-specific deployment, unrelated legacy seed scripts, full regression suites, private records, generated outputs, installed packages and Git history are excluded. This is a source review copy. Local changes disappear when the temporary database closes. 

