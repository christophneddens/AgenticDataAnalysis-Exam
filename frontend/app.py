import time
import httpx
import plotly.io as pio
import streamlit as st
from api_client import ApiClient

st.set_page_config(page_title="DataStream AI", layout="wide")

if "token" not in st.session_state:
    st.session_state.token = None
if "active_session_id" not in st.session_state:
    st.session_state.active_session_id = None
if "last_error" not in st.session_state:
    st.session_state.last_error = None

client = ApiClient(token=st.session_state.token)

if not st.session_state.token:
    st.title("DataStream AI — Sign In")
    tab_login, tab_register = st.tabs(["Login", "Register"])

    with tab_login:
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login")
            if submitted:
                try:
                    token = client.login(username, password)
                    st.session_state.token = token
                    st.session_state.last_error = None
                    st.rerun()
                except httpx.HTTPError as exc:
                    st.error(f"Login failed: {exc}")

    with tab_register:
        with st.form("register_form"):
            reg_user = st.text_input("Username", key="reg_user")
            reg_pass = st.text_input("Password", type="password", key="reg_pass")
            reg_submitted = st.form_submit_button("Register")
            if reg_submitted:
                try:
                    client.register(reg_user, reg_pass)
                    st.success("Registered. Switch to Login.")
                except httpx.HTTPError as exc:
                    st.error(f"Registration failed: {exc}")
    st.stop()

with st.sidebar:
    st.title("Workspace")
    if st.button("Logout"):
        st.session_state.token = None
        st.session_state.active_session_id = None
        st.session_state.last_error = None
        st.rerun()

    st.subheader("Upload CSV")
    uploaded = st.file_uploader("Choose a CSV", type=["csv"])
    if uploaded is not None and st.button("Upload Dataset"):
        try:
            client.upload_dataset(uploaded.name, uploaded.getvalue())
            st.success(f"Uploaded {uploaded.name}")
            st.rerun()
        except httpx.HTTPError as exc:
            st.error(f"Upload failed: {exc}")

    datasets = []
    try:
        datasets = client.list_datasets()
    except httpx.HTTPError as exc:
        st.error(f"Could not load datasets: {exc}")

    dataset_options = {f"{d['filename']} (#{d['id']})": d["id"] for d in datasets}
    selected_ds_label = st.selectbox(
        "Dataset for new session",
        options=["None"] + list(dataset_options.keys()),
    )
    selected_ds_id = None if selected_ds_label == "None" else dataset_options[selected_ds_label]
    new_title = st.text_input("Session title", value="New Analysis")
    if st.button("Create Session"):
        try:
            created = client.create_session(title=new_title, dataset_id=selected_ds_id)
            st.session_state.active_session_id = created["id"]
            st.session_state.last_error = None
            st.rerun()
        except httpx.HTTPError as exc:
            st.error(f"Could not create session: {exc}")

    st.subheader("Sessions")
    sessions = []
    try:
        sessions = client.list_sessions()
    except httpx.HTTPError as exc:
        st.error(f"Could not load sessions: {exc}")

    for s in sessions:
        label = f"{s['title']} (#{s['id']})"
        if st.button(label, key=f"sess_{s['id']}", use_container_width=True):
            st.session_state.active_session_id = s["id"]
            st.session_state.last_error = None
            st.rerun()

st.title("Data Analysis Chat")

if st.session_state.last_error:
    st.error(st.session_state.last_error)
    st.session_state.last_error = None

session_id = st.session_state.active_session_id
if not session_id and sessions:
    session_id = sessions[0]["id"]
    st.session_state.active_session_id = session_id

if not session_id:
    st.info("Create or select a session from the sidebar to begin.")
    st.stop()

try:
    session_data = client.get_session(session_id)
except httpx.HTTPError as exc:
    st.error(f"Failed to load session: {exc}")
    st.stop()

for msg in session_data.get("messages", []):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

for viz in session_data.get("visualizations", []):
    try:
        fig = pio.from_json(viz["figure_json"])
        st.plotly_chart(fig, use_container_width=True)
    except Exception as exc:
        st.warning(f"Could not render chart: {exc}")

prompt = st.chat_input("Ask a question about your data...")
if prompt:
    with st.chat_message("user"):
        st.markdown(prompt)

    try:
        enqueued = client.submit_query(session_id=session_id, query=prompt)
        task_id = enqueued["task_id"]
        deadline = time.monotonic() + 120.0
        state = "PENDING"
        task_info = {}
        with st.spinner("Running analysis..."):
            while time.monotonic() < deadline:
                task_info = client.get_task(task_id)
                state = task_info.get("status")
                if state in {"SUCCESS", "FAILURE"}:
                    break
                time.sleep(1.0)

        if state not in {"SUCCESS", "FAILURE"}:
            st.session_state.last_error = "Analysis timed out after 120 seconds."
        elif state == "FAILURE":
            st.session_state.last_error = f"Task failed: {task_info.get('error') or 'Unknown worker error'}"
        else:
            result = task_info.get("result") or {}
            if result.get("success") is False:
                st.session_state.last_error = f"Analysis failed: {result.get('error') or 'Agent execution error'}"
        st.rerun()
    except httpx.HTTPError as exc:
        st.session_state.last_error = f"Query request failed: {exc}"
        st.rerun()
