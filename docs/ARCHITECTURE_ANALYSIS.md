# Architecture Analysis: DataStream AI POC

## 1. Current architecture
The current POC runs as a single Streamlit process serving browser visitors directly without authentication or multi-tenant isolation. Within that process, the UI page (Pages/python_visualisation_agent.py) coordinates the agent and executes Python code directly via exec (Pages/graph/tools.py) while calling the external LLM API (Groq). Transient runtime data lives in memory (st.session_state and persistent_vars), whereas files and generated artifacts are written to local disk (uploads/, images/, and data_dictionary.json). Because everything shares one server process and local filesystem, restarts lose in-memory state and concurrent users share data.

## 2. The five risks: experiments and findings

### Risk 1: Reboot amnesia
Experiment: Reloaded or restarted the app after selecting files (tips.csv) and chatting

Observation: Chat history is empty, while tips.csv remains under Data Management

Evidence in the code: Pages/python_visualisation_agent.py (lines 10–11, 28) saves uploads to disk (uploads/), while chat state stays in memory

Root cause: In-memory chat state is not persisted across reloads/restarts while uploaded files remain on disk

Impact in production: Across 500 client companies, restarts wipe active chat context while leaving orphaned files behind

Fix: Persist chat/session state in a database and tie file lifecycles to sessions or workspaces

### Risk 2: Multi-user data leak
Experiment: User A ran secret_note = "private note of user A" in the chat interface, while User B opened a separate private browser window to http://localhost:8501, checked Data Management, selected tips.csv, and ran print(secret_note) in the chat

Observation: User B could see the shared file list under Select files to analyze and retrieve User A's secret note value when running print(secret_note)

Evidence in the code: data_analysis_streamlit_app.py has no login or authentication mechanism; in Pages/graph/tools.py, persistent_vars is initialized on line 17 and populated on lines 59 and 80; in Pages/python_visualisation_agent.py, lines 28 and 33 save and list CSV files inside the shared uploads/ directory

Root cause: The application lacks user and session isolation and shares both execution state (persistent_vars) and filesystem resources (uploads/ and the shared data_dictionary.json) across all visitors

Impact in production: Across 500 client companies, sensitive raw data, column descriptions, and Python execution variables could leak or be overwritten across tenants and sessions, creating severe data privacy and security risks

Fix: The new version must enforce authentication and tenant/session isolation, scope execution state strictly per session/user, and separate uploaded files, data dictionaries (data_dictionary.json), and working paths per user or organization

### Risk 3: Analysis volatility
Experiment: Created a plot, then reloaded/restarted while checking the pickle folder

Observation: The chart disappears from the UI, but its .pickle file remains on disk unlinked to any chat

Evidence in the code: Pages/graph/tools.py (line 80) tracks plotly_figures in memory while .pickle files sit on disk without persistent session/chat metadata

Root cause: Serialized plot files on disk are decoupled from persistent session/chat state

Impact in production: Across 500 client companies, orphaned .pickle files accumulate, charts vanish from view, and auditability degrades

Fix: Link plot artifacts to persistent session/chat IDs in metadata storage and add cleanup rules

### Risk 4: Scalability bottleneck
Experiment: Ran concurrent requests, file operations, and analyses against the single app instance

Observation: Everything shares one process, local folders (uploads/, pickle dir), and in-memory state

Evidence in the code: data_analysis_streamlit_app.py runs a single Streamlit process (pg.run()) with synchronous file I/O and shared persistent_vars in Pages/graph/tools.py

Root cause: Single-process stateful design using local disk and shared memory instead of scalable services

Impact in production: Across 500 client companies, concurrent uploads, heavy code runs, and shared I/O cause CPU/RAM/disk bottlenecks and slowdowns

Fix: Decouple heavy compute and file I/O into worker/object-storage components and scale horizontally

### Risk 5: Unsafe code execution
Experiment: Sent HACKED, listdir, and len commands in chat

Observation: HACKED appeared in the server terminal (tab 1), .env showed in the file listing, and a key length was returned

Evidence in the code: Pages/graph/tools.py (around lines 53–59) executes Python code directly in the server process with access to exec_globals, files, and environment variables

Root cause: User/LLM-generated Python runs unsandboxed with server process privileges and access to .env/filesystem

Impact in production: Across 500 client companies, arbitrary code execution can expose .env secrets, tamper with files, or compromise the host

Fix: Run code inside isolated, resource-limited sandboxes/containers without .env/secret access and manage secrets securely

## 3. Technology stack (current and target)
Current	Target
Streamlit (single process, UI + logic)	Streamlit (thin frontend / screens only) + FastAPI (REST API + JWT auth)
In-memory (st.session_state, persistent_vars)	PostgreSQL (users, sessions, chat history, chart metadata/artifacts)
Local filesystem (uploads/, images/, data_dictionary.json)	Isolated/scoped object or persistent storage + PostgreSQL records
Direct exec in app process	Isolated sandbox execution + Redis queue + Celery workers
No task queue or monitoring	Redis (broker/queue) + Celery workers + Flower (monitoring)
Groq LLM API	Groq LLM API (called from Celery worker / backend)

## 4. Target architecture
+---------+       +---------------------+       +--------------------+       +------------+
| Browser | <---> | Streamlit           | <---> | FastAPI            | <---> | PostgreSQL |
+---------+       | (screens only)      |       | (with JWT)         |       +------------+
                  +---------------------+       +---------+----------+              ^
                                                          |                         |
                                                          v                         |
                                                  +---------------+                 |
                                                  | Redis (queue) |                 |
                                                  +-------+-------+                 |
                                                          |                         |
                                                          v                         |
                                                  +---------------+       +------+  |
                                                  | Celery worker | <---> | Groq |  |
                                                  | (agent &      |       +------+  |
                                                  |  sandbox)     |-----------------+
                                                  +-------+-------+ (saves messages & charts)
                                                          ^
                                                          |
                                                  +---------------+
                                                  | Flower        |
                                                  | (monitors)    |
                                                  +---------------+

## 5. Key design decisions
Why PostgreSQL for memory: Moving chat history, session state, and chart/artifact metadata out of process memory and local files into PostgreSQL ensures durability across restarts and container replacements while supporting structured relational queries and ACID consistency across concurrent requests.

Why Celery: Offloading agent runs and Python execution from the web request thread to Celery workers (backed by Redis) prevents slow LLM/analysis jobs from blocking the API or Streamlit UI, enables horizontal worker scaling, and allows centralized monitoring via Flower.

How data isolation works: Every request authenticates via JWT and scopes reads and writes by user/tenant and session ID across API endpoints, database queries, queued jobs, and storage paths—preventing cross-user access to variables, uploaded files, data dictionaries, or generated charts.


## 6. Implementation strategy
Database: Define the PostgreSQL schema (users, sessions, messages, files, charts/dictionaries) and run migrations with database tests.  

Login: Implement user authentication and JWT issuance/verification in FastAPI with auth and unauthorized-access tests.  

Sessions: Add session management endpoints and database persistence scoped to authenticated users, testing cross-session isolation.  

Agent with history in the database: Load conversation history and scoped context from PostgreSQL and persist assistant/user turns.  

Sandbox: Isolate Python execution in a restricted sandbox environment without direct access to host secrets (.env) or other users' files, testing escape and secret-access attempts. 

Celery: Wire FastAPI to enqueue tasks in Redis for Celery workers to run the agent and sandbox, write messages and charts back to PostgreSQL, and expose worker visibility in Flower.   Frontend: Refactor Streamlit into thin screens communicating with FastAPI via JWT and rendering persisted messages and charts.  

Docker: Containerize all services (Streamlit, FastAPI, Redis, Celery worker, Flower, PostgreSQL) with Compose/orchestration and run end-to-end smoke and restart tests.   
