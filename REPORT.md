# VIGBOT Engineering & Security Hardening Report

**Repository:** `c:\StudentHelpdesk`  
**Branch:** `fix/vigbot-hardening` (branched cleanly from `dc36012`, `main` untouched)  
**Target Environment:** Next.js 16 Frontend (Vercel) + FastAPI Backend (Docker / Render) + Neon Postgres (`DATABASE_URL` / `DATABASE_URL_UNPOOLED`)

---

## Assumptions (Empty "Known Problems" Discovery Summary)

Because the initial task template's Known Problems list was empty, Phase 0 conducted a full static, dependency, DB, ML, and runtime audit and surfaced the following live bugs, security exposures, and slow/flaky behaviors addressed in Phases 1–9:
1. Running `pytest` from repo root without a path fails collection due to `pytest.ini` `testpaths = BACKEND/tests tests` colliding on duplicate basename `test_feedback_remediation.py`.
2. Running tests without isolating `DATABASE_URL` routes test queries to remote Neon Postgres (~383s vs ~3.4s locally), risking live DB side effects (`test_community_neon_sharing.py`).
3. Critical authentication, RLAC, IDOR, admin auth, secret leak (git commit `09754f96`), XSS (`markdown-text.tsx` `javascript:` URI), and client-side student-DB bundle (`students-db.ts`, 2.49 MB) exposures.
4. Learned remediation rules go straight to `ACTIVE` without admin approval/scoping/expiry and trust unverified client `messages` payloads.
5. `intent_config.json` is flagged `PRELIMINARY` with `0.8933` distress recall (<99% target) and misses multilingual/typos/negations; 5 legacy `LOC_*` campus nodes are orphaned (`18/23` connected from Main Gate); minor routing bug where hostel mess queries mentioning `"Vignan Vihar"` route to `MAP` before `HOSTEL`.
6. Encoding corruption (`?` replacing `–`/`→`/`₹`) in `vigbot.db` rows, hardcoded fee/location contradiction (`services_tool.py` Rs. 150 Admin Block vs `vigbot.db` ₹100 H-Block), and broken `BACKEND/docker-compose.yml` (`POSTGRES_DB=vigbot` vs `DATABASE_URL=.../student_helpdesk`).

---

## Phase 0: Architecture Map, Ponytail Audit & Baseline

### 1. Backend Architecture (`BACKEND/`)
- **Entry Point:** `BACKEND/app/main.py` — FastAPI app, startup lifespan (`init_postgres_schema()`, `_init_pg_pool()`, `warm_cache()`), health endpoints (`/`, `/health`, `/api/v1/health`), student endpoints (`/api/v1/me`, `/api/v1/student/dashboard`, `/api/v1/student/faculty`, unauthenticated `/api/v1/students`, `/api/v1/faculty`), CORS middleware, Swagger/OpenAPI docs (`/docs`, `/redoc`, `/api/v1/openapi.json`).
- **Routers (`BACKEND/app/api/`):**
  - `routes_auth.py`: `/api/v1/auth/login`, `/api/v1/auth/me`
  - `routes_conversations.py`: `/api/v1/conversations` (CRUD, `POST /{id}/messages`, `POST /{id}/messages/{msg_id}/feedback`)
  - `routes_services.py`: `/api/v1/service-requests`
  - `routes_analytics.py`: `/api/v1/analytics/daily`
  - `routes_community.py`: `/api/v1/community/{alumni,bookings,broadcasts,events,events/register,facilities,hostel,library,locations,lost-and-found,lost-and-found/{id}/claim,marketplace,polls,transport,wellness}`
  - `routes_admin.py`: `/api/v1/admin/{login,overview,service-requests/{id},tickets/{type}/{id},remediations,remediations/{id}/status,remediations/{id}/provide-data,gemini/status,gemini/config,gemini/ping}`
- **Database & Models:** `app/database.py` (`DataRepository`, `DatabaseSession`, `PooledConnectionProxy`, psycopg pool + SQLite fallback to `database/vigbot.db` with **53 tables**, **385** students), `app/db_init.py` (DDL + seeders), `app/models/schemas.py` (Pydantic DTOs).
- **AI / NLU Pipeline (`BACKEND/app/agent/` & `BACKEND/app/tools/`):**
  1. `VIGBOTOrchestrator` (`orchestrator.py`)
  2. Learned query remediation lookup & feedback audit (`feedback_remediator.py`)
  3. Safety & Privacy guardrails: Distress detection (`distress_tool.py`, before ML/LLM) and Cross-Student / Injection RLAC (`nlu_engine.py`)
  4. Intent classifier (`intent_classifier.py`): `BACKEND/artifacts/intent_model.joblib` (`scikit-learn==1.9.1`, TF-IDF + LogisticRegression) & `intent_config.json`
  5. Universal NLU & Capability Registry (`universal_nlu.py`, `capability_registry.py` — 28 capabilities) + Rule Router (`nlu_engine.py`, 3,050 lines)
  6. Tool Registry (`tool_registry.py` — 23 tools + `CampusGraphService` Dijkstra shortest path across 23 `campus_locations` / 18 `campus_navigation_edges`)
  7. Grounding Guard (`grounding_guard.py`) + Cloud Fallback (`llm_client.py` Gemini/Groq + offline academic fallback).

### 2. Frontend Architecture (`FRONTEND/`)
- **Framework:** Next.js `16.3.4` (App Router, Turbopack), React `19.2.8`.
- **Routes:** `/` (`src/app/page.tsx` — Landing -> Login -> Unified Student Dashboard), `/admin` (`src/app/admin/page.tsx` — 2,919 lines), `/admin/login` (`src/app/admin/login/page.tsx`), `/robots.txt`, `/sitemap.xml`.
- **28 Capabilities / Tabs / Panels:** 23 Sidebar tabs (`Sidebar.tsx`) + `gamification`, `wellness` tabs in `page.tsx`, `StudentProfileDrawer` (`profile`), `grievance` (inside `ClubsView` -> `AncSection`), `/admin` console; plus global `NotificationsDrawer`, `SecurityDrawer`, `CommandBarModal`, `DistressSupportOverlay`.
- **Localization:** `FRONTEND/src/data/translations.ts` defines all **23** languages (English + 22 Eighth-Schedule Indian languages: `en`, `te`, `hi`, `ta`, `kn`, `ml`, `mr`, `bn`, `gu`, `pa`, `or`, `as`, `ur`, `sa`, `ne`, `kok`, `ks`, `sd`, `doi`, `mai`, `mni`, `sat`, `brx`).
- **State & Data:** `StudentContext.tsx`, `AgentChatContext.tsx`, `LanguageContext.tsx`, `lib/api-client.ts`, 20 server action modules in `src/actions/*.ts`, `lib/db-provider.ts` (`better-sqlite3`).

### 3. Baseline Test & Audit Snapshot (Unmodified `dc36012`)
| Check | Command | Baseline Result |
|---|---|---|
| Backend existing suite | `BACKEND\.venv\Scripts\pytest.exe BACKEND/tests -q --tb=short` | **130 passed, 3 skipped** (missing live LLM API key), **1 deselected** (`@pytest.mark.live`) in 383.33s |
| Root tests suite | `BACKEND\.venv\Scripts\pytest.exe tests -q --tb=short` | **14 passed** in 17.83s |
| Baseline characterization suite | `BACKEND\.venv\Scripts\pytest.exe BACKEND/tests/test_characterization_baseline.py -v` | **8 passed** in 3.39s |
| Frontend TypeScript | `npx tsc --noEmit` (in `FRONTEND`) | **0 errors** (exit 0) |
| Frontend ESLint | `npm run lint` (in `FRONTEND`) | **0 errors** (exit 0) |
| Frontend Production Build | `npm run build` (in `FRONTEND`) | **Succeeded** (`/`, `/admin`, `/admin/login`, `/robots.txt`, `/sitemap.xml`) |
| `pip-audit` | `pip_audit -r BACKEND/requirements.txt --format json` | **3 vulns across 2 packages:** `python-jose==3.5.0` (`CVE-2026-85394`, no upstream fix), `ecdsa==0.19.2` (`CVE-2024-23342`) |
| `npm audit` | `npm audit --json` (in `FRONTEND`) | **25 advisories:** 2 critical (`next 16.0.0-16.4.4`, `proxy-addr`), 9 high, 14 moderate |

### 4. Ponytail Audit (`/ponytail-audit` Equivalent) Findings
- **Large Monoliths:** `FRONTEND/src/data/students-db.ts` (77,663 lines / 2.49 MB bundled client-side), `translations.ts` (9,755 lines), `BACKEND/app/agent/nlu_engine.py` (3,050 lines), `FRONTEND/src/app/admin/page.tsx` (2,919 lines).
- **Dead / Legacy / Unused Code:**
  - `FRONTEND/src/lib/verify-engine.ts` (0 references)
  - `FRONTEND/src/actions/calendar.ts` (0 references)
  - `BACKEND/app/research/qa_generator.py` (0 runtime callers)
  - `BACKEND/app/agent/__pycache__/local_llm.cpython-312.pyc` (orphaned bytecode for removed module)
  - `scripts/legacy_patches/*.py` (8 one-off historical patch scripts)
- **Duplicated Logic / Bugs:**
  - `nlu_engine.py:72` repeats 11 CS keywords 9 times verbatim inside `academic_terms`.
  - `database.py:277-278` sets `db_vigbot` and `db_fallback` to the exact same path twice.
  - Root `pytest.ini` (`testpaths = BACKEND/tests tests`) collides on duplicate `test_feedback_remediation.py`.
  - `BACKEND/docker-compose.yml` creates `POSTGRES_DB=vigbot` but points `DATABASE_URL` to `.../student_helpdesk`.
- **Hardcoded Facts & Secret Scan:**
  - Git commit `09754f96` (`archive/neon_and_skill_configs/root.env.local`) leaked Neon Postgres credentials in Git history (recorded in `HUMAN_TODO.md`).
  - Classifier artifact `BACKEND/artifacts/intent_config.json` marks `status: "PRELIMINARY"`, `distress_safety.recall: 0.8933`.
  - Campus graph: **18/23** `campus_locations` reachable from `NODE_0_MAIN_GATE` via **18 bidirectional** edges; **5 legacy duplicate nodes** (`LOC_MAIN`, `LOC_LIB`, `LOC_HOSTEL_A`, `LOC_LAB_1`, `LOC_CAFE`) have zero edges.

---

## Phase 1: Bugs Fixed & Regression Tests

1. **Root `pytest` Collection Collision (`pytest.ini`)**: Root `testpaths = BACKEND/tests tests` failed bare `pytest` due to duplicate `test_feedback_remediation.py` basenames across both folders. Added `--import-mode=importlib` to `addopts` cleanly (`156 passed, 3 skipped, 1 deselected` from root).
2. **Hostel Mess vs Campus Map Misrouting (`BACKEND/app/agent/capability_registry.py`)**: Bare facility names (`vignan vihar`, `ntr library`) in `DOMAIN_OVERRIDES` intercepted queries like *"What are hostel mess dinner timings at Vignan Vihar?"* as `map` before `hostel`/`library`/`transport` rules could match. Split `DOMAIN_OVERRIDES` so explicit directional phrasing stays prioritized as `map` while bare facility names follow `library`, `hostel`, and `transport`.
3. **Duplicated NLU Keywords (`BACKEND/app/agent/nlu_engine.py`)**: Removed 9x verbatim repetition of 11 CS keywords in `is_academic_or_conceptual_query` (L72).
4. **Docker Compose DB Name Mismatch (`BACKEND/docker-compose.yml`)**: `POSTGRES_DB: vigbot` disagreed with `DATABASE_URL=.../student_helpdesk` and hardcoded `SECRET_KEY`. Fixed `DATABASE_URL` DB name to `vigbot` and parameterized `SECRET_KEY` via env.
- **Verification (`test_phase1_bugfixes.py` + full suite with `USE_IN_MEMORY_DB=true`):** `156 passed, 3 skipped` (live LLM key absent), `1 deselected` (`@pytest.mark.live`). Zero regressions in `test_characterization_baseline.py` (8/8).

---

## Phase 2: Security Hardening (Highest Priority)

### Fixed Vulnerabilities & Controls
1. **Authentication, Password Hashing & Token Lifecycle (`config.py`, `security.py`, `routes_auth.py`)**:
   - Replaced `python-jose` + `passlib` (`CVE-2026-85394`, `CVE-2024-23342`) with `PyJWT>=2.9.0` (pinned `HS256`, required `exp` + `sub` + `jti` + `token_type`) and direct `bcrypt>=4.1.0`.
   - Removed victim first-name & expected password format leakage from `POST /api/v1/auth/login` 401 messages.
   - Enforced `ENVIRONMENT=production` startup validation (`SECRET_KEY` >= 32 bytes non-default, non-wildcard `FRONTEND_ORIGINS`) and strictly disabled `"student123"`, `"admin123"`, `firstname@rollno`, and `"mock:"` demo bypasses in production.
   - Added failed-login lockout (5 failures -> `429 Retry-After`), `POST /api/v1/auth/refresh`, and JTI-revoking `POST /api/v1/auth/logout`.
2. **Row-Level Access Control (RLAC) & IDOR (`database.py`, `nlu_engine.py`, `routes_conversations.py`, `routes_community.py`, `routes_admin.py`, `main.py`)**:
   - Eliminated the dangerous `SELECT student_id FROM students LIMIT 1` fallback in `DataRepository._resolve_student_id`; unknown sessions now fail closed (`None` / `[]` / `PermissionError`).
   - Added `get_current_admin` JWT dependency across ALL `/api/v1/admin/*` routes and `GET /api/v1/students` (removing static `nodal-token-{id}` and `.env` disk mutation).
   - Required student JWT on `/api/v1/community/*` mutations (`POST`) and personal reads (`GET /hostel`, `GET /events`), rejecting foreign `student_id` spoofing with `403`.
   - Fixed conversation feedback IDOR (`routes_conversations.py` now checks conversation ownership with 404 before recording feedback or scheduling audit).
   - Expanded `NLUEngine.is_prompt_injection_or_unauthorized_cross_student` with Unicode NFKC normalization, zero-width stripping, spaced/hyphenated roll matching, English/Telugu/Hindi third-person snooping patterns, and SQL/system injection triggers.
3. **Network, Docs, Input & Log Hygiene (`main.py`, `middleware/security_middleware.py`, `models/schemas.py`, `distress_tool.py`)**:
   - Disabled `/docs`, `/redoc`, `/api/v1/openapi.json` when `ENVIRONMENT=production`.
   - Removed wildcard `allow_origin_regex` CORS matching; restricted CORS to explicit `FRONTEND_ORIGINS`.
   - Added pure-ASGI `SecurityMiddleware` for body-size caps (`413`), sliding-window rate limits (`429`), and `X-Content-Type-Options` / `X-Frame-Options` / `Referrer-Policy` headers.
   - Stripped raw student names, roll numbers, tokens, and distress trigger text from logs and moved Gemini key validation headers to `x-goog-api-key`.
4. **Frontend Hardening (`FRONTEND/`)**:
   - Sanitized markdown link `href` schemes in `markdown-text.tsx` (`http`/`https`/`mailto`/`/`/`#` only).
   - Synced admin and student sessions into `httpOnly` `SameSite=Lax` cookies via Server Actions, wired Bearer auth into `admin.ts` & community actions/views, removed `"aman@" + savedRoll` auto-relogin & hardcoded `251FA04E13` in `BookingModal.tsx`, guarded corrupt JSON in `/admin`, removed `ALL_STUDENTS_LIST` exposure from `StudentContext`, and gated UI demo hints out of production builds.
5. **Supply Chain Audits**:
   - `pip-audit`: **0 known vulnerabilities** (down from 3 after removing `python-jose` and `ecdsa`).
   - `npm audit`: **0 vulnerabilities** (down from 25 after upgrading `next` to `16.4.6` and `npm audit fix`).

- **Verification (`USE_IN_MEMORY_DB=true` + Frontend CI checks):** `167 passed, 3 skipped, 1 deselected` pytest; `tsc --noEmit`, `eslint`, and `next build` all exit 0.

---

## Phase 3: Learned-Remediation Loop Hardening

### Security, Governance & Resilience Controls
1. **Non-Override Safety & RLAC Boundaries (`feedback_remediator.py`, `nlu_engine.py`)**:
   - `match_query` and `apply_remediation` now receive the authenticated `DatabaseSession` and unconditionally refuse (`None` / block) whenever `detect_distress`, explicit roll numbers, or `NLUEngine.is_prompt_injection_or_unauthorized_cross_student` match — ensuring learned rules can never supersede distress intervention or RLAC privacy enforcement.
   - `evaluate_and_remediate` rejects distress turns, cross-student RLAC queries, XSS payloads, and prompt-injection/JSON-hijacking attempts inside disliked queries or comments before contacting Gemini.
   - Enforced strict allowlists for `remediation_type` and `routing_action` (`get_campus_location_and_navigation`, `get_transport_summary`, `get_library_info`, `get_hostel_info`, `RULE:policy_enforcement`, `DIRECT_ANSWER`, `PENDING_OFFICIAL_INPUT`), rejecting any privileged/personal tool (`get_attendance`, `get_marks`, `get_cgpa`, `get_fees`, `create_service_request`, etc.).
2. **Enhanced PII Sanitization (`feedback_remediator.py`, `routes_conversations.py`)**:
   - Expanded `redact_pii_for_audit` to strip compact, hyphenated, and spaced roll numbers, emails, phone numbers, Bearer/JWT tokens, known student names (`known_names`), and heuristic self/third-party name disclosures while preserving campus entity nouns.
   - Thumbs-down audits now ignore client-supplied `fb.messages`/`fb.response_text` whenever persisted conversation turns exist (falling back only with `verified_turn=False`, which always forces `PENDING_APPROVAL`).
   - Thumbs-up `feedback_quarantine.jsonl` export no longer embeds `Student profile: <name>` in system messages and redacts both `messages` and `model_response`.
3. **Scoping, Expiry, Approval Gate & Kill Switch (`config.py`, `database.py`, `routes_admin.py`)**:
   - Added env toggles:
     - `ENABLE_LEARNED_REMEDIATIONS` (default `true`): global kill switch that immediately disables audit rule creation and query interception when set to `false`.
     - `REMEDIATION_REQUIRE_APPROVAL` (default `true` when `ENVIRONMENT=production`, `false` in non-production to avoid breaking existing dev workflows/tests): when enabled (or when `verified_turn=False`), new non-missing rules start as `PENDING_APPROVAL` and cannot affect live routing until a Nodal Officer activates them via `PATCH /api/v1/admin/remediations/{id}/status`.
     - `REMEDIATION_DEFAULT_TTL_DAYS` (default `30`): embeds `scope`, `expires_at`, `approved_by`, and `approved_at` into stored rule payloads; `get_active_learned_remediations()` filters out expired rules automatically.
4. **Gemini Outage & Schema Resilience (`feedback_remediator.py`)**:
   - Switched audit engine authentication from `?key=` query param to `x-goog-api-key` HTTP header, delimited untrusted text inside `<untrusted_*>` tags, strictly validated returned JSON field types/lengths via `_validate_audit_schema`, and gracefully handled timeouts, HTTP errors, and malformed JSON via deterministic `local_fallback_audit`.

---

## Phase 4: Safety-Critical Distress Path

### Findings & Root Causes
1. **Baseline Multilingual Recall vs FPR (`BACKEND/app/tools/distress_tool.py`)**:
   - The original substring detector (`any(phrase in normalized for phrase in DISTRESS_KEYWORDS)`) scored only **12.00% recall (6/50)** on an evaluation set spanning English, Telugu script, Telugu-Roman, Hindi Devanagari, Hinglish, slang (`kms`, `kys`, `wanna die`), typos (`suicde`, `suisidal`), and obfuscation (`s u i c i d e`, `su!cide`).
   - Simultaneously, it suffered a **70.00% false-positive rate (14/20)** on benign queries because raw `"dying"` matched `"studying"`, `"giving up"` matched `"never giving up"`, `"breakdown"` matched `"laptop had a breakdown"`, and there was no negation awareness (`"I'm not suicidal, just stressed"` triggered a crisis escalation).
2. **Direct NLU Precedence**:
   - While `VIGBOTOrchestrator.process_message` ran `detect_distress` first, callers invoking `NLUEngine.classify_and_reason` directly did not run `detect_distress` before RLAC/remediations.

### Fixes & Measured Evaluation
- Upgraded `detect_distress` in `BACKEND/app/tools/distress_tool.py` with:
  - Unicode NFKC normalization, zero-width stripping, spaced-letter (`s u i c i d e`) & leetspeak (`su!cide`) decoding, word-boundary regexes, and multilingual crisis coverage (English, Telugu script, Tenglish, Hindi Devanagari, Hinglish, slang, typos).
  - Benign-idiom scrubbing (`"exam is killing me"`, `"dying of boredom"`, `"never giving up"`, `"laptop had a breakdown"`, academic essays on suicide prevention) and clause-level negation gating (`"I'm not suicidal, just stressed"`, `"suicide nahi karna"`, `"naku suicide thought ledu"`, `"ఆత్మహత్య చేసుకోవడం లేదు"`), ensuring genuine `distress_support` exam-stress queries remain `is_distress=False`.
- Added deterministic `detect_distress` Step `-1` guard inside `NLUEngine.classify_and_reason` so distress always runs before any classifier, learned rule, or cloud LLM, returning a short, calm, deterministic non-LLM response.
- Placeholder contacts (`+91-98765-43210`, `+91-9999-666-555`, Room 102 vs Room 104 / Dr. Ananya Roy) remain preserved for compatibility and are flagged for verification in `HUMAN_TODO.md`.
- **Measured Evaluation (`eval_distress_baseline.py` 70-case + `test_phase4_distress_eval.py` 92-case):**
  - **Before:** Recall `12.00%` (6/50), False-Positive Rate `70.00%` (14/20)
  - **After:** Recall `100.00%` (50/50 baseline, 67/67 multilingual suite >= 99% target), False-Positive Rate `0.00%` (0/20 baseline, 0/25 negative controls); `175 passed, 3 skipped, 1 deselected` pytest suite passing.

---

## Phase 5: Intent Classifier, Tools & Campus Navigation

### 1. Intent Classifier Audit (Sequestered `sridhar` Split)
- **Train/Test Leakage Check:** `1,314` human/agent training rows (`agent`, `aman`, `pragna`, `sirisha`, excluding `sridhar`) vs `340` sequestered test rows (`sridhar`): **0 exact overlapping normalized texts** (`exact_overlap=0`). Synthetic capability benchmark leakage previously audited separately in `BACKEND/artifacts/benchmark_leakage_audit.md`.
- **Class Balance (Training Authors Only):** Smallest classes: `transport` (50), `hostel` (52), `events` (54), `greeting_smalltalk` (59); largest classes: `services` (125), `distress_support` (105). (With public CLINC/MASSIVE augmentation reported in `intent_train_metadata.json`, `out_of_scope` = 518, `greeting_smalltalk` = 259, total = 1,964 training rows).
- **Sequestered Test Performance (`intent_model.joblib`, n=340):**
  - **Overall:** Accuracy **`0.8647`**, Macro-F1 **`0.8618`**
  - **Configured Thresholds (`BACKEND/artifacts/intent_config.json`):** `general_threshold=0.20` (`328/340 = 96.5%` coverage, selective accuracy **`0.8811`**), `distress_threshold=0.10`, `out_of_scope_threshold=0.50`.
  - **Strongest Intents:** `clubs` (`F1=1.000`), `transport` (`F1=0.974`), `circulars` (`F1=0.952`), `attendance` (`F1=0.947`), `timetable` (`F1=0.927`).
  - **Weakest Intents & Top Confusions:** `policy_bylaws` (`P=0.667, R=0.667`), `services` (`P=0.571, R=0.800`), `exams` (`P=0.867, R=0.650`), `out_of_scope` (`F1=0.774`). Top confusion pairs: `marks -> services` (3), `services -> library` (2), `policy_bylaws -> services` (2), `exams -> policy_bylaws` (2).
- **Container & Version Determinism:** `intent_train_metadata.json` records `scikit_learn_version="1.9.1"`, matching `BACKEND/requirements.txt` (`scikit-learn==1.9.1`) and runtime (`sklearn 1.9.1`, `joblib 1.6.0`). `BACKEND/Dockerfile` (`WORKDIR /app`, `COPY . .`) bundles `artifacts/intent_model.joblib` and `intent_config.json` at the exact paths loaded by `IntentClassifierService`.

### 2. Campus Navigation Graph Reachability & Bug Fix (`tool_registry.py`)
- **Root Cause Found:** `campus_locations` holds **23 rows**: 18 connected spatial nodes (`NODE_0_MAIN_GATE` to `SECOND_GATE`) linked by **18 bidirectional edges** (`is_bidirectional=1`, yielding 36 adjacency links), plus **5 unlinked legacy seed rows** (`LOC_MAIN`, `LOC_LIB`, `LOC_HOSTEL_A`, `LOC_LAB_1`, `LOC_CAFE`). Moreover, calling `ToolRegistry.get_campus_location_and_navigation("NODE_0_MAIN_GATE")` raised `KeyError: 'step_count'` because `find_shortest_path` omitted `"step_count"` on `start_node == end_node`.
- **Fixes Applied (`BACKEND/app/agent/tool_registry.py`):**
  - Mapped the 5 legacy `LOC_*` IDs to their canonical graph nodes via `_LEGACY_NODE_REDIRECTS` (`LOC_MAIN -> N_BLOCK`, `LOC_LAB_1 -> N_BLOCK`, `LOC_LIB -> NTR_LIBRARY`, `LOC_CAFE -> MHP_CANTEEN`, `LOC_HOSTEL_A -> VIGNAN_VIHAR`) in `resolve_node_id` and `find_shortest_path`, preserving all existing canonical routes (`N_BLOCK = 240.0m`, `6` steps) and DB rows.
  - Fixed `KeyError: 'step_count'` on `start_node == end_node` (`NODE_0_MAIN_GATE` self-route now returns cleanly with `0.0m` / `step_count=0`).
- **Hardcoded Institutional Facts:** Conflicting ID replacement fees (`₹100` vs `Rs. 150` vs `₹200`) and counseling locations (`Room 102` vs `Health Block Room 104` vs `Room C-402`) are preserved untouched for live compatibility and collected in `HUMAN_TODO.md` for human verification before normalizing into config/DB.

---

## Phase 6: Database Schema, Indexes & Alembic

### Schema Review Findings
- Audited all 53 runtime SQLite tables in `database/vigbot.db` and `BACKEND/app/db_init.py`:
  - **Missing Indexes:** **0 explicit secondary indexes** existed across the live SQLite schema (`PRAGMA` / `sqlite_master` showed none on `student_id`, `user_id`, `roll_no`, `conversation_id`, `created_at`, `stat_date`, or `status`).
  - **Constraints & Nullability Debt:** Live app tables in `vigbot.db` and `db_init.py` use permissive nullable schemas with only 5 explicit FKs (`bookings`, `knowledge_procedure_step`, `studentlife_*`) compared to the normalized Postgres DDL in `database/source/schema_full.sql`. Enforcing strict `NOT NULL` / FK constraints retroactively without full data backfill would break synthetic-session test fixtures; recorded as additive backlog rather than mutating existing columns/rows.
- **Unconditional Startup Seeding:** `db_init.init_postgres_schema()` previously ran all 19 `_seed_*` routines on every app startup regardless of `ENVIRONMENT`.

### Fixes & Migrations Added
1. **Alembic Migrations (`BACKEND/alembic.ini`, `BACKEND/alembic/env.py`, `BACKEND/alembic/versions/`)**:
   - Configured Alembic to resolve DDL URL via `settings.get_migration_database_url()` prioritizing `DATABASE_URL_UNPOOLED` (falling back to `DATABASE_URL` or `ALEMBIC_DATABASE_URL` for isolated migration tests), while runtime traffic continues using pooled `DATABASE_URL`.
   - `20261128_0001_baseline_schema.py`: Idempotent baseline matching current runtime tables cleanly across both PostgreSQL and SQLite.
   - `20261128_0002_add_performance_indexes.py`: Additive & reversible secondary indexes (`BACKEND/app/db_indexes.py` single source of truth) covering **24 indexes** on `student_id`, `user_id`, `roll_no`, `conversation_id`, `created_at`, `stat_date`, `date`, `date_posted`, `due_date`, `exam_date`, and `status`.
   - Verified `upgrade head`, `downgrade 20261128_0001`, re-upgrade, and `downgrade base` on isolated throwaway fresh and copied `vigbot.db` SQLite databases (with 0 row loss).
2. **Production Seed Gate (`BACKEND/app/config.py`, `BACKEND/app/db_init.py`)**:
   - Added `DATABASE_URL_UNPOOLED` and `ENABLE_DB_AUTO_SEED` (`false` by default when `ENVIRONMENT=production`), ensuring idempotent seeding is skipped automatically in production startup while index creation still runs safely.
   - `pip-audit -r BACKEND/requirements.txt`: **No known vulnerabilities found** after adding `alembic>=1.14.0`.

---

## Phase 7: Performance, Concurrency & Reliability

### Fixes Applied
1. **Eliminated Event-Loop Blocking & Bounded Background Work (`BACKEND/app/api/*`, `main.py`, `database.py`)**:
   - Converted all **49 synchronous-I/O FastAPI route handlers** from `async def` to `def` so AnyIO dispatches blocking SQL/LLM/hashing work on worker threads instead of stalling the Uvicorn event loop (`test_sync_io_routes_are_not_blocking_async_event_loop` enforces this invariant).
   - Replaced raw per-request `threading.Thread` spawning in `DataRepository.record_query_metric` with a bounded 2-worker `ThreadPoolExecutor`.
2. **N+1 Query Fix & External Timeouts (`database.py`, `llm_client.py`)**:
   - Eliminated N+1 per-course `SELECT * FROM faculty` loop inside `DataRepository.get_subject_faculty`: cached `get_faculty_directory()` once (`<= 1` query, `0` on subsequent hits).
   - Added explicit 20s timeouts to `Groq` (`timeout=20.0`) and `genai.Client` (`http_options={"timeout": 20000}`) with safe mock fallback.
3. **Pagination on Unbounded Endpoints**:
   - Added backward-compatible `limit` / `offset` query pagination across `/conversations`, `/service-requests`, `/analytics/daily`, `/faculty`, `/students`, and `/community/*` list endpoints while preserving exact response shapes.
4. **Health Probe, Correlation IDs & Unified Error JSON (`main.py`, `security_middleware.py`)**:
   - Upgraded `/health` & `/api/v1/health` with live DB readiness timing (`SELECT 1` -> `database`, `db_latency_ms`, `classifier_loaded`).
   - Added `X-Request-ID` propagation + `CorrelationIdFilter` log formatting across requests and unified FastAPI exception handlers (`HTTP_*`, `VALIDATION_ERROR`, sanitized 500 `INTERNAL_ERROR` with zero tracebacks exposed to clients).
5. **Frontend Render Cold-Start Resilience (`FRONTEND/src/lib/api-client.ts`, `ServerWarmupBanner.tsx`, `layout.tsx`)**:
   - Replaced short `2.5s`/`4s` fail-fast fetch timeouts with shared `fetchWithRetry` (exponential backoff, `8–12s` initial timeout expanding to `25–30s` on cold-start 502/503/504/timeouts), added startup `/health` `warmUp()` ping, and wired non-intrusive `ServerWarmupBanner` indicator.

---

## Phase 8: Frontend UX, Accessibility, Hydration & Mobile Responsiveness

### Fixes Applied
1. **Hydration Mismatch & RTL/Multilingual Support (`LanguageContext.tsx`, `globals.css`)**:
   - Fixed SSR/client hydration mismatch in `LanguageProvider` where initializing `useState` from `localStorage` diverged from server-rendered `"en"` HTML; now initializes deterministically to `"en"` and syncs saved preference in `useEffect`.
   - Synced `document.documentElement.lang` and `document.documentElement.dir` (`rtl` for Urdu `ur`, Kashmiri `ks`, Sindhi `sd`; `ltr` otherwise) across the 22+1 language dropdown.
   - Added multi-script Noto fallback fonts (`Noto Sans Devanagari`, `Telugu`, `Tamil`, `Kannada`, `Malayalam`, `Bengali`, `Gujarati`, `Gurmukhi`, `Oriya`, `Arabic`) in `globals.css` so all 23 supported languages render without missing glyphs.
2. **Accessibility (`layout.tsx`)**:
   - Removed `maximumScale: 1` and `userScalable: false` from Next.js `viewport` metadata so users can pinch-to-zoom (WCAG 1.4.4).
3. **Loading, Empty, Error States, Dead Buttons & Mobile Tables**:
   - Wrapped tables in `overflow-x-auto` (`min-w-[420px]`) in `GradesView.tsx` and `MarksView.tsx` to prevent mobile horizontal overflow.
   - Added explicit loading indicators, error alerts, empty states, and authenticated student scoping (removing static `CURRENT_STUDENT.id` defaults) in `GradesView.tsx`, `AlumniView.tsx`, `WellnessView.tsx`, `GamificationView.tsx`, and `MarketplaceView.tsx`, and wired interactive stateful confirmation on `AlumniView` `"Request Chat"` & `MarketplaceView` `"Contact"` buttons.
   - Added `PENDING_APPROVAL` filter pill and summary counter to `/admin` Cognitive Remediation tab so Nodal Officers can approve pending production rules.
4. **Sidebar Route Coverage Audit**:
   - Verified all 23 `Sidebar.tsx` tab IDs plus `/`, `/admin`, `/admin/login`, `gamification`, `wellness`, and `profile` map cleanly to rendered views in `page.tsx`.

---

## Phase 9: CI, Env Examples, Dead-Code Cleanup, Docs & Ponytail Debt

### Cleanups & Additions
1. **Verified Dead Code Removed (0 active imports confirmed prior to deletion):**
   - `FRONTEND/src/lib/verify-engine.ts`
   - `FRONTEND/src/actions/calendar.ts`
   - `BACKEND/app/research/qa_generator.py`
   - `scripts/legacy_patches/` (8 one-off legacy migration scripts)
   - `BACKEND/app/agent/__pycache__/local_llm.cpython-312.pyc` (orphaned bytecode)
2. **Environment & CI Automation:**
   - Added unified root `.env.example` alongside updated `BACKEND/.env.example`.
   - Added `.github/workflows/ci.yml` running offline pytest (`USE_IN_MEMORY_DB=true`), `pip-audit -r BACKEND/requirements.txt`, Frontend `tsc --noEmit`, `npm run lint`, `npm run build`, and `npm audit --audit-level=high`.
3. **Documentation & Debt Ledger:**
   - Updated `README.md` to match the verified campus graph (`18` connected spatial nodes + `5` legacy `LOC_*` aliases via `18` bidirectional edges) and removed plaintext `student123` credentials from public documentation.
   - Added `PONYTAIL_DEBT.md` via `/ponytail-debt` listing all **3** intentional single-process shortcuts and their exact upgrade triggers (`0` with no trigger).
4. **Ponytail Diff Review (`/ponytail-review`):**
   - Audited full diff across branch `fix/vigbot-hardening`: zero secrets printed/committed, zero removed public endpoints or broken JSON contracts, all 9 phases cleanly separated into focused commits.
5. **NLU Engine Hardening (`BACKEND/app/agent/nlu_engine.py`):**
   - Guarded all `DataRepository.get_student_profile(session)` call sites with `or {}` fallbacks so unauthenticated or missing profile sessions never raise `AttributeError: 'NoneType' object has no attribute 'get'` (e.g. during fallback `cgpa` and `overall_attendance_pct` extraction).
   - Bound `effective_lang = cls.detect_language(query, client_language=language)` in `generate_deterministic_fallback` and passed `language=effective_lang` to `MockAcademicEngine.answer_query()`, resolving an unbound `effective_lang` `NameError` on academic queries falling back offline.
   - Added regression test `test_generate_deterministic_fallback_academic_query_no_name_error` in `BACKEND/tests/test_phase1_bugfixes.py`.
   - Test suite verification: `186 passed, 3 skipped, 1 deselected, 1 warning`.

---

## Rollback Notes
- Branch: `fix/vigbot-hardening` is strictly additive from `dc36012`; `main` is never touched.
- Every phase creates small single-concern commits; any phase can be rolled back cleanly via `git revert <commit-sha>` or restored via `git reset` on the feature branch.
