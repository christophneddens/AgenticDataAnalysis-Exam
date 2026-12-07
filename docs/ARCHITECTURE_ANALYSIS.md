# Architecture Analysis: DataStream AI POC

## 1. Current architecture
The POC runs as a single Streamlit process serving browser visitors directly without authentication or user isolation. The UI page (`Pages/python_visualisation_agent.py`) invokes the agent (`Pages/backend.py`) and executes generated Python directly via `exec` (`Pages/graph/tools.py`) while calling Groq. Runtime state resides in memory (`st.session_state`, `persistent_vars`), while uploaded CSVs, Plotly `.pickle` files, and `data_dictionary.json` sit on local disk.

    Browser <---> Streamlit Process (page + agent + exec + st.session_state + persistent_vars) <---> Groq
                         |
                         +---> Local Disk (uploads/, images/*.pickle, data_dictionary.json)

## 2. The five risks: experiments and findings

### Risk 1: Reboot amnesia
- **Experiment:** Reloaded the page or restarted the app after uploading `tips.csv` and running chat turns.
- **Observation:** Chat history is cleared after reload/restart, while `tips.csv` still appears in Data Management.
- **Evidence in the code:** `Pages/python_visualisation_agent.py` writes files to `uploads/` (lines 10–11, 28) and lists them (line 33), while chat messages live in memory (`st.session_state`, lines 129–130).
- **Root cause:** Chat history is kept only in volatile memory while uploaded files are written directly to local disk without session lifecycle linkage.
- **Impact in production:** Across 500 client companies, container restarts or reloads lose active analysis context while leaving unlinked files on disk.
- **Fix:** Persist users, sessions, and messages in PostgreSQL and scope datasets to authenticated users and sessions.

### Risk 2: Multi-user data leak
- **Experiment:** User A set `secret_note = "private note of user A"` in chat while User B opened a separate private session, inspected files, and ran `print(secret_note)`.
- **Observation:** User B saw the shared file list and read User A's note.
- **Evidence in the code:** No login guard in `data_analysis_streamlit_app.py`; `persistent_vars` is created on line 17 and updated on lines 59 and 80 in `Pages/graph/tools.py`; `uploads/` and `data_dictionary.json` are shared across visitors.
- **Root cause:** No authentication and shared global state (`persistent_vars`, `uploads/`, `data_dictionary.json`) across all sessions.
- **Impact in production:** Across 500 client companies, raw datasets, descriptions, and execution variables can leak or collide across tenants.
- **Fix:** Enforce JWT authentication, isolate files per user (`uploads/user_{id}/`), and scope sessions/messages/visualizations by `user_id` in PostgreSQL.

### Risk 3: Analysis volatility
- **Experiment:** Generated a Plotly chart, then reloaded/restarted while checking the serialized pickle artifact directory.
- **Observation:** The chart disappears from the UI view, while its `.pickle` file remains on disk without session/chat linkage.
- **Evidence in the code:** `Pages/graph/tools.py` tracks `plotly_figures` in `persistent_vars` (line 80) and `Pages/python_visualisation_agent.py` loads/renders figures (lines 147–149) without durable database records tied to a session.
- **Root cause:** Generated visualizations are not stored as durable session records in a database.
- **Impact in production:** Across 500 client companies, charts vanish on reload/restart while orphaned artifacts accumulate on disk.
- **Fix:** Store Plotly chart JSON in PostgreSQL `visualizations` rows linked to `session_id` and render via `plotly.io.from_json`.

### Risk 4: Scalability bottleneck
- **Experiment:** Code review of the single-process Streamlit app, synchronous `exec` loop, and shared local disk I/O.
- **Observation:** All HTTP/UI traffic, LLM calls, and Python executions run inside one stateful Streamlit process on one host.
- **Evidence in the code:** `data_analysis_streamlit_app.py` runs a single Streamlit navigation app (`pg.run()`), while `Pages/backend.py` (`graph.invoke`, line 34) and `Pages/graph/tools.py` (`exec`, line 58) block the request thread.
- **Root cause:** Stateful single-process execution with local filesystem coupling prevents horizontal scaling across stateless workers.
- **Impact in production:** Across 500 client companies (and even 10+ concurrent users running heavy analyses), synchronous execution and local state cause contention and bottlenecks.
- **Fix:** Move state to PostgreSQL, decouple agent/sandbox runs into Celery workers backed by Redis, and run stateless API/worker replicas horizontally.

### Risk 5: Unsafe code execution
- **Experiment:** Sent `HACKED`, `listdir`, and `len` prompts in chat and tested module/attribute access.
- **Observation:** Commands executed in the server environment, `.env` appeared in directory listings, and secrets/host state were reachable.
- **Evidence in the code:** `Pages/graph/tools.py` runs `exec(code, exec_globals)` (lines 52–59) directly inside the server process with unrestricted host environment/filesystem access.
- **Root cause:** Arbitrary code executes in-process without AST/import filtering, environment sanitization, memory limits, or timeouts.
- **Impact in production:** Across 500 client companies, arbitrary code execution can expose `.env` secrets, access other files, or crash/compromise the host.
- **Fix:** Execute code in a restricted subprocess sandbox with AST validation, import allowlist, sanitized environment (no `.env` secrets), `RLIMIT_AS` memory cap, and timeout.

## 3. Technology stack

| Current | Target |
| :--- | :--- |
| Streamlit (UI + agent + `exec`) | Streamlit (UI only) + FastAPI (JWT API) |
| In-memory (`st.session_state`, `persistent_vars`) | PostgreSQL (users, datasets, sessions, messages, visualizations) |
| Local disk (`uploads/`, `images/*.pickle`, `data_dictionary.json`) | Per-user `uploads/` volume + PostgreSQL records |
| Direct in-process `exec` | Subprocess sandbox + Redis + Celery workers + Flower |
| Groq API | Groq API via `ChatOpenAI` in worker |

## 4. Target architecture

    Browser ---> Streamlit (screens only) ---> FastAPI (with JWT) ---> PostgreSQL
                                                    |                     ^
                                                    v                     |
                                              Redis (queue)               |
                                                    |                     |
                                                    v                     |
                                        Celery worker (agent & sandbox) --+
                                           ^        |
                                           |        v
                                        Flower     Groq

## 5. Key design decisions
- **Why PostgreSQL for memory:** Provides ACID persistence across restarts and concurrent requests for users, datasets, sessions, messages, and visualizations instead of ephemeral `st.session_state` or local files.
- **Why Celery:** Offloads slow LLM + sandbox executions from FastAPI request handlers onto background workers via Redis, with Flower visibility and horizontal worker scaling.
- **How data isolation works:** JWT auth identifies `current_user`; all dataset, session, message, visualization, and task endpoints filter or verify `user_id` (returning `404` on foreign IDs), and files are stored under `uploads/user_{id}/`.

## 6. Implementation strategy
Build order with tests at each step: database -> login -> sessions -> agent with DB history -> sandbox -> Celery -> frontend -> Docker.

Success criteria:
- All `pytest backend/tests` suites pass with `>= 70%` coverage in Docker.
- `docker compose up -d --build` brings up `postgres`, `redis`, `backend`, `worker`, `flower`, and `frontend` with healthy status.
- Multi-user isolation (`404` on foreign resources), persistence across restarts, and sandbox attack blocking all work end-to-end.

## 7. Phase 2 design & security rationale

- **FastAPI vs. Streamlit backend:** Streamlit is stateful per browser WebSocket session and couples UI rendering to execution, which prevents horizontal scaling and clean multi-tenant API boundaries. FastAPI provides a stateless REST API that scales horizontally across workers while keeping PostgreSQL and Redis as the single source of truth.
- **CORS configuration (FRONTEND_URL instead of *):** Browsers enforce Same-Origin Policy on cross-origin requests from `http://localhost:8501` to `http://localhost:8000`. Using allow_origins=["*"] with allow_credentials=True is unsafe and rejected by browsers for credentialed requests, so CORS explicitly restricts origins to FRONTEND_URL.
- **Global exception handler:** Uncaught server exceptions return a generic JSON 500 payload (`{"detail": "Internal server error", "request_id": ...}`) instead of Python tracebacks, preventing internal file paths, SQL details, or library versions from leaking to clients while allowing log correlation via X-Request-ID.
- **Structured logging:** Emitting JSON logs (request_id, method, path, status, duration_ms, error_type) makes logs machine-parseable for log aggregators, latency percentiles, and incident debugging across distributed containers (backend and worker).
- **Password hashing:** Storing plaintext passwords exposes user credentials immediately if the database or a backup is leaked (and compromises users who reuse passwords). Passwords are hashed with bcrypt (salted one-way hash); the stored hash cannot be reversed or submitted directly as a password to log in because the login endpoint hashes the candidate password and compares digests.
- **JWT expiry:** Tokens without expiration grant permanent access if leaked via XSS, logs, or shared machines. Short-lived access tokens (JWT_EXPIRE_MINUTES=60, i.e., 1 hour) limit the exposure window of a stolen token, while refresh tokens (stored/rotated securely) can be added when longer sessions without re-login are needed.
