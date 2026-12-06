# Architecture Analysis: DataStream AI POC

## 1. Current architecture

## 2. The five risks: experiments and findings

### Risk 1: Reboot amnesia

### Risk 2: Multi-user data leak
Experiment: User A ran secret_note = "private note of user A" in the chat interface, while User B opened a separate private browser window to http://localhost:8501, checked Data Management, selected tips.csv, and ran print(secret_note) in the chat

Observation: User B could see the shared file list under Select files to analyze and retrieve User A's secret note value when running print(secret_note)

Evidence in the code: data_analysis_streamlit_app.py has no login or authentication mechanism; in Pages/graph/tools.py, persistent_vars is initialized on line 17 and populated on lines 59 and 80; in Pages/python_visualisation_agent.py, lines 28 and 33 save and list CSV files inside the shared uploads/ directory

Root cause: The application lacks user and session isolation and shares both execution state (persistent_vars) and filesystem resources (uploads/ and the shared data_dictionary.json) across all visitors

Impact in production: Across 500 client companies, sensitive raw data, column descriptions, and Python execution variables could leak or be overwritten across tenants and sessions, creating severe data privacy and security risks

Fix: The new version must enforce authentication and tenant/session isolation, scope execution state strictly per session/user, and separate uploaded files, data dictionaries (data_dictionary.json), and working paths per user or organization

### Risk 3: Analysis volatility

### Risk 4: Scalability bottleneck

### Risk 5: Unsafe code execution

## 3. Technology stack (current and target)

## 4. Target architecture

## 5. Key design decisions

## 6. Implementation strategy
