import json
import os
from pathlib import Path
import pandas as pd
from typing import Any
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy.orm import Session
from typing_extensions import Annotated, TypedDict
from backend.db.models import AnalysisSession, Dataset, Message, Visualization
from backend.security.code_sandbox import run_in_sandbox

SYSTEM_PROMPT = """You are a data analysis assistant.
You have a tool `execute_python` that runs Python code in an isolated sandbox with pandas (`pd`), numpy (`np`), plotly (`px`, `go`), and `datasets` (a dict mapping dataset name to DataFrame; if there is one dataset, `df` is also available).
Important: Python variables do NOT persist between `execute_python` calls. Always write self-contained code in each call.
To return charts, assign Plotly figures to variables or call `save_fig(fig)`.
Provide a clear, concise answer based on the tool output."""


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


def _build_llm() -> ChatOpenAI:
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("GROQ_API_KEY") or ""
    base_url = os.environ.get("LLM_API_BASE", "https://api.groq.com/openai/v1")
    model = os.environ.get("LLM_MODEL", "openai/gpt-oss-20b")
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.3,
    )


class AgentManager:
    def __init__(self, llm: ChatOpenAI | None = None):
        self.llm = llm or _build_llm()

    def _load_history(self, db: Session, session_id: int) -> list[BaseMessage]:
        rows = (
            db.query(Message)
            .filter(Message.session_id == session_id)
            .order_by(Message.id.asc())
            .all()
        )
        history: list[BaseMessage] = []
        for row in rows:
            if row.role == "user":
                history.append(HumanMessage(content=row.content))
            elif row.role == "assistant":
                history.append(AIMessage(content=row.content))
        return history

    def _get_dataset_paths(self, db: Session, session_obj: AnalysisSession) -> dict[str, str]:
        if session_obj.dataset_id is None:
            return {}
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == session_obj.dataset_id, Dataset.user_id == session_obj.user_id)
            .first()
        )
        if not ds:
            return {}
        return {Path(ds.filename).stem: ds.file_path}

    def process_query(
        self,
        query: str,
        db: Session,
        session_id: int,
        context: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        session_obj = db.query(AnalysisSession).filter(AnalysisSession.id == session_id).first()
        if not session_obj:
            return {
                "success": False,
                "synthesis": "",
                "error": "Session not found",
                "figures": [],
            }

        dataset_paths = context if context is not None else self._get_dataset_paths(db, session_obj)
        collected_figures: list[str] = []

        if dataset_paths:
            lines = []
            for name, path in dataset_paths.items():
                try:
                    cols = ", ".join(pd.read_csv(path, nrows=0).columns)
                except Exception:
                    cols = "unknown"
                lines.append(f"- datasets['{name}'] with columns: {cols}")
            dataset_note = "Datasets in this session:\n" + "\n".join(lines)
            if len(dataset_paths) == 1:
                dataset_note += "\nThe only dataset is also available as `df`."
        else:
            dataset_note = "No dataset is attached to this session."
        system_prompt = SYSTEM_PROMPT + "\n\n" + dataset_note

        @tool
        def execute_python(thought: str, code: str) -> str:
            """Execute Python data analysis code in a sandbox and return stdout/errors. thought: one short sentence on what the code does. code: the Python code to run."""
            res = run_in_sandbox(code=code, datasets=dataset_paths)
            for fig_json in res.get("figures", []):
                collected_figures.append(fig_json)
            if not res.get("ok"):
                return f"Error: {res.get('error', 'Unknown error')}\nOutput:\n{res.get('output', '')}"
            out = res.get("output", "").strip()
            return out if out else "Code executed successfully (no stdout)."

        llm_with_tools = self.llm.bind_tools([execute_python]).with_retry(stop_after_attempt=3)
        tools_by_name = {"execute_python": execute_python}

        def agent_node(state: AgentState) -> dict[str, Any]:
            msgs = [SystemMessage(content=system_prompt), *state["messages"]]
            response = llm_with_tools.invoke(msgs)
            return {"messages": [response]}

        def tool_node(state: AgentState) -> dict[str, Any]:
            last_msg = state["messages"][-1]
            outputs: list[ToolMessage] = []
            for call in getattr(last_msg, "tool_calls", []) or []:
                fn = tools_by_name.get(call["name"])
                if fn is None:
                    tool_out = f"Unknown tool: {call['name']}"
                else:
                    tool_out = fn.invoke(call["args"])
                outputs.append(ToolMessage(content=str(tool_out), tool_call_id=call["id"]))
            return {"messages": outputs}

        def route_after_agent(state: AgentState) -> str:
            last_msg = state["messages"][-1]
            if getattr(last_msg, "tool_calls", None):
                return "tools"
            return END

        graph_builder = StateGraph(AgentState)
        graph_builder.add_node("agent", agent_node)
        graph_builder.add_node("tools", tool_node)
        graph_builder.add_edge(START, "agent")
        graph_builder.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
        graph_builder.add_edge("tools", "agent")
        graph = graph_builder.compile()

        prior_messages = self._load_history(db, session_id)
        user_msg = Message(session_id=session_id, role="user", content=query)
        db.add(user_msg)
        db.commit()

        try:
            result_state = graph.invoke({"messages": [*prior_messages, HumanMessage(content=query)]})
            final_ai = result_state["messages"][-1]
            raw_content = getattr(final_ai, "content", "")
            if isinstance(raw_content, list):
                synthesis = "".join(
                    item.get("text", "") if isinstance(item, dict) else str(item)
                    for item in raw_content
                )
            else:
                synthesis = str(raw_content)

            assistant_msg = Message(session_id=session_id, role="assistant", content=synthesis)
            db.add(assistant_msg)

            for fig_json in collected_figures:
                normalized = fig_json if isinstance(fig_json, str) else json.dumps(fig_json)
                db.add(Visualization(session_id=session_id, figure_json=normalized))

            db.commit()
            return {
                "success": True,
                "synthesis": synthesis,
                "error": None,
                "figures": collected_figures,
            }
        except Exception as exc:
            db.rollback()
            return {
                "success": False,
                "synthesis": "",
                "error": str(exc),
                "figures": [],
            }
