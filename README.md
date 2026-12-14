# EduPulse

**Academic intelligence and student support** · React · Django REST Framework · MySQL · Local Qwen3

Ayla scored 90%, 90% and 95% on her project rehearsals. In the same course, her SQL lab marks fell from 76% to 69% to 60%. A single course average hides that difference. EduPulse shows teachers the assessments behind each finding and gives students a private space to plan what comes next.

[Watch the 5:16 demonstration](https://github.com/Ashad-001/EduPulse/releases/tag/v3-showcase) · [Run locally](INSTALL.md) · [Award Edition research snapshot](https://github.com/Ashad-001/EduPulse/tree/award-edition)

![Rowan reviews Ayla’s SQL laboratory trend alongside evidence of strong project work](docs/labs.jpg)

> All records shown are fictional. This branch contains V3 development **after** the undergraduate evaluation. The thesis evaluated Award Edition at `e5a8e59`.

## Follow one student across three workspaces

| Workspace | What to explore |
| --- | --- |
| Administrator | Inspect the course register, memberships and permissions. Review source capabilities and mapping conflicts where configured. |
| Teacher | Open Ayla’s Database Systems report, switch assessment series, and inspect the evidence. Review a draft before explicitly releasing guidance. |
| Student | Read Rowan’s message, check released marks, explore course and GPA targets, and ask for study guidance with supporting evidence. |

![Ayla’s private goal planner with an adjusted project mark](docs/planner.jpg)

## How the numbers work

- **Comparable evidence.** The [rule engine](source/backend/api/services/v3_mixed_intelligence.py) separates concerns, strengths and insufficient evidence. Ayla’s last lab was 21/35, or 60%. The series fell by 16 percentage points. A separate fictional benchmark rule requires three consecutive comparable marks strictly below 60%. Exactly 60% does not qualify. Missing submissions require submission evidence.
- **Weighted planning.** The [calculator](source/backend/api/services/award_goal_math.py) divides 47.4 earned points by 65% graded weight to give 72.92% standing. Reaching 80% needs (80 − 47.4) / 0.35 = 93.14% on the rest. Full marks cap the outcome at 82.4%. Changing the project to 25/50 and the final to 94/100 gives 47.4 + 7.5 + 18.8 = 73.7%. These assumptions stay private.
- **Academic history.** The simulated SIS reports a 3.34 GPA. The independent calculation agrees after rounding 40.1 quality points / 12 credits. At a hypothetical 2.35 over six new credits, the combined GPA would be 3.01.

## Architecture

```mermaid
flowchart TD
  M[Moodle reader] --> G[Scoped retrieval and mapping]
  S[Fictional SIS provider] --> G
  G --> R[Review and reconciliation]
  R --> C[(Canonical records and provenance)]
  C --> P[Publication checks]
  P --> E[Authorized released evidence]
  E --> D[Rules and planning calculators]
  D --> A[Bounded academic assistant]
  A --> Q[Local Qwen3 via Ollama]
  Q --> V[Validate selected facts or fall back]
  D --> API[Django REST API]
  V --> API
  API --> UI[React and Vite workspaces]
```

The diagram shows integration paths across the project. The standalone preview builds an in-memory SQLite semester. It uses a local fictional history response. It does not require a running MySQL, Moodle or SIS service.

**AI boundary.** The [assistant](source/backend/api/services/v3_assistant.py) resolves supported questions and prepares authorized facts. [Qwen3 4B](source/backend/api/services/award_narrative.py) selects a structured plan. The server validates the selection and renders academic values from the evidence. A timeout or invalid plan can return a labeled deterministic explanation. The model cannot assign marks or send guidance.

![The local assistant explains its evidence in the student workspace](docs/assistant.jpg)

**Integration boundary.** The [Moodle extension](source/dev/managed-moodle/local_edupulsemanaged) supports bounded reads from an authorized installation. Source ingestion and student release are separate operations. The [fictional SIS adapter](source/dev/ep026/simulated_sis.py) demonstrates a proposed integration contract. Genuine eMada connectivity requires an authorized specification and institutional approval.

## Run the showcase

Use a short Windows checkout path with Python 3.12, Node 22 and npm 10. Follow [installation and role login](INSTALL.md). The [review configuration](reviewer_settings.py) creates temporary signing values. No external API key is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r source/backend/requirements.txt
npm --prefix source/frontend ci
.\.venv\Scripts\python.exe source/.rehearsal/serve-ep030c-synthetic.py
```

Open [the local preview](http://127.0.0.1:15361/login). The [mixed assessment generator](source/dev/ep024/seed_mixed.py) and [support history](source/.rehearsal/ep030d_support_fixture.py) recreate fictional records on startup. Stopping the preview discards session changes.

## Evaluation and limits

The original Award acceptance record reported 51 of 52 criteria demonstrated. X5 remained unverified. These are functional checks on fictional records, not a measure of educational effectiveness.

In a separate V3 Programming Practice example, three quizzes averaged 70% before an active plan and two averaged 85% afterward. The 15 percentage point difference does not establish causation. This history predates the Database Systems message shown in the video.

No university-wide deployment has been completed. Independent privacy and security review, load testing, real integration contracts and evaluation with consenting participants remain future work.

## Provenance

This clean export is based on `1d121067d8d0fc431164c8f8df6be1cc64bc987c` with the later EP-030D presentation adjustments described in [INSTALL.md](INSTALL.md). Original Git history, private environments and academic documents are excluded. AI tools assisted implementation, debugging, testing and documentation. The local Qwen3 assistant is a separate application component.

No open-source licence has been granted for the project. Bundled third-party assets retain their own terms.
