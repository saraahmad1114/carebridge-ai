# CareBridge AI — Agentic Patient Navigation (prototype)

Mobile-first healthcare **navigation** app: understand care instructions, prepare for
appointments, discover community resources, organize follow-up tasks.

> **Safety & compliance:** CareBridge supports navigation and education. It does **not**
> diagnose, prescribe, or replace qualified healthcare professionals. This is a
> **synthetic-data prototype and is NOT HIPAA compliant**. Do not enter real medical
> records or PHI. Emergencies: call 911 (US crisis line: 988).

Built from `CareBridge_AI_PRD.pdf` v1.0 at **$0**: Expo React Native + TypeScript,
FastAPI, real **LangGraph** orchestration, Gemini → Groq → extractive LLM routing
(free tiers, env keys only; works extractively with no keys).

## Architecture

```
Expo app (5 tabs: Home / Assistant / Resources / Care / Profile)
        │  HTTPS JSON, bearer token in SecureStore, no AI keys on device
FastAPI backend
        │
LangGraph agent: classify_intent → safety_check → tool_router
                 → compose → faithfulness_check → human_confirmation
        ├─ tool: kb_retrieval   (BM25 + TF-IDF over synthetic approved KB, citations)
        ├─ tool: resource_search (synthetic directory, provenance + verified date)
        └─ tool: task_proposal   (never saved until user confirms)
LLM (optional): Gemini primary → Groq fallback → extractive last resort
Store: in-memory (Postgres substitute — resets on restart, demo data reseeds)
```

Agent trace is returned with every chat response (`agent_trace`) so the workflow is
inspectable. Uploaded/retrieved text is treated as untrusted data: instruction-like
lines are stripped and flagged (prompt-injection defense, tested).

## Safety behavior (P0, tested)
- Emergency symptoms → short immediate guidance to call 911, no lengthy workflow.
- Diagnose / prescribe / medication-change requests → refuse + redirect to clinician.
- KB answers carry citations (title, source, verified date); weak retrieval →
  explicit insufficient-evidence answer instead of guessing.
- Proposed tasks (chat or document) are **not saved until the user confirms**;
  task deletion also requires confirmation.

## Run locally
```bash
# backend
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --reload            # http://localhost:8000/health
.venv/bin/python -m pytest test_main.py -q     # 18 tests
.venv/bin/python eval_retrieval.py             # synthetic retrieval eval

# mobile (Expo Go, free preview)
cd apps/mobile && npm install && npx expo start
# point at your backend: EXPO_PUBLIC_API_URL=http://<your-ip>:8000 npx expo start
```
Demo accounts (synthetic): `patient@carebridge.demo` / `demo1234`,
`caregiver@carebridge.demo` / `demo1234`. If the backend is asleep/unreachable the
app offers a clearly labeled **demo mode** with synthetic data.

## Deploy free on Render (owner step)
`render.yaml` is a one-click Blueprint (free plan, Docker, health check `/health`).
In Render: New → Blueprint → select this repo → paste free `GEMINI_API_KEY` and
`GROQ_API_KEY` values when prompted (keys are created by the owner at
aistudio.google.com/apikey and console.groq.com/keys; never commit them).
Free tier sleeps after inactivity — first request can take ~30–60s.

## Tests & evaluation
- Backend: **18 pytest tests pass** — auth/isolation, emergency + diagnosis/medication
  refusal, citations/insufficient-evidence, document summary with page refs and
  proposed-tasks-not-saved, injection neutralization, resources provenance,
  tasks/appointments CRUD + delete confirmation, notifications/feedback/dashboard.
- Mobile: `tsc --noEmit` passes. No physical-device run yet.
- Retrieval eval: 12 synthetic cases vs 12-doc synthetic KB —
  Recall@1 1.000, Recall@5 1.000, MRR 1.000. Tiny synthetic set; **not** a clinical
  quality claim. See `EVAL.md`.

## PRD traceability — built vs not yet
| PRD item | Status |
|---|---|
| P0 Auth + onboarding, dashboard | ✅ register/login/me, onboarding, Home dashboard |
| P0 AI navigation assistant + RAG citations | ✅ LangGraph workflow, cited KB answers, insufficient-evidence |
| P0 PDF upload + summary | ✅ PDF/TXT/MD, status, page-referenced summary, proposed tasks w/ confirmation |
| P0 Care tasks CRUD | ✅ create/edit/complete/delete (delete needs confirmation) |
| P1 Resource discovery | ✅ search/detail, source + verified date + needs-confirmation flag (synthetic directory) |
| P1 Appointment preparation | ✅ appointments, prep questions + checklist, citations |
| P1 Notifications/reminders | ✅ in-app notification center; push notifications not wired |
| Mobile UX/a11y | ✅ 5 tabs, large-text toggle, labels, loading/empty/offline/demo states |
| P2 FHIR integration | ❌ not built (roadmap) |
| P2 Advanced multi-agent | ⚠️ single orchestrated LangGraph workflow with named tools (PRD §14 recommends starting here) |
| Postgres / Qdrant-pgvector / S3 / Redis | ❌ $0 substitutes: in-memory store, local BM25+TF-IDF, in-memory docs |
| Expo Router/NativeWind/TanStack/Zustand/RHF | ❌ simplified: single-file tab nav + StyleSheet (documented deviation) |
| HIPAA compliance | ❌ prototype only; needs vendor/contract/policy review before any real PHI |
| App Store / TestFlight | ❌ needs Apple Developer account ($99/yr); Expo Go preview is free |
| Real resource directory / approved clinical KB | ❌ synthetic content only, clearly labeled |

## API
`POST /auth/register|login`, `GET /users/me`, `PATCH /users/me/preferences`,
`GET /dashboard`, `POST /chat/messages`, `GET /chat/conversations[/{id}]`,
`POST /documents/upload`, `GET /documents[/{id}]`, `POST /documents/{id}/summarize`,
`GET /resources/search`, `GET /resources/{id}`, `POST|GET /appointments`,
`POST /appointments/{id}/prep`, `POST|GET /tasks`, `PATCH|DELETE /tasks/{id}`,
`POST /tasks/confirm`, `GET /notifications`, `POST /notifications/{id}/read`,
`POST /feedback`, `GET /metrics`, `GET /audit`, `GET /health`.
Interactive docs at `/docs` when running.
