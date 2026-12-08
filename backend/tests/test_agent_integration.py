import pandas as pd
from langchain_core.messages import AIMessage
from backend.agents.agent_manager import AgentManager
from backend.db.models import AnalysisSession, Dataset, User
from backend.tests.conftest import ToolCapableFakeLLM


def test_agent_manager_processes_query_and_persists_history(test_db_session, tmp_path):
    db, _ = test_db_session
    csv_path = tmp_path / "census.csv"
    pd.DataFrame({"age": [25, 35, 45], "income": [40000, 60000, 80000]}).to_csv(csv_path, index=False)

    user = User(username="analyst", hashed_password="hashed_password")
    db.add(user)
    db.commit()
    db.refresh(user)

    ds = Dataset(user_id=user.id, filename="census.csv", file_path=str(csv_path))
    db.add(ds)
    db.commit()
    db.refresh(ds)

    sess = AnalysisSession(user_id=user.id, dataset_id=ds.id, title="Census Run")
    db.add(sess)
    db.commit()
    db.refresh(sess)

    fake_llm = ToolCapableFakeLLM(
        messages=iter([
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "execute_python",
                        "args": {"thought": "Run the code.", "code": "print('mean_age:', round(df['age'].mean(), 1))"},
                        "id": "call_census",
                    }
                ],
            ),
            AIMessage(content="The mean age is 35.0."),
        ])
    )

    mgr1 = AgentManager(llm=fake_llm)
    out = mgr1.process_query(query="What is the mean age?", db=db, session_id=sess.id)
    assert out["success"] is True
    assert "35.0" in out["synthesis"]

    mgr2 = AgentManager(llm=ToolCapableFakeLLM(messages=iter([AIMessage(content="Follow-up ok")])))
    history = mgr2._load_history(db, sess.id)
    assert len(history) == 2
    assert history[0].content == "What is the mean age?"
    assert history[1].content == "The mean age is 35.0."


def test_agent_alice_memory_and_sandbox_block_in_loop(test_db_session):
    db, _ = test_db_session
    user = User(username="alice_user", hashed_password="hashed_password")
    db.add(user)
    db.commit()
    db.refresh(user)

    sess = AnalysisSession(user_id=user.id, title="Alice Session")
    db.add(sess)
    db.commit()
    db.refresh(sess)

    fake_llm = ToolCapableFakeLLM(
        messages=iter([
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "execute_python",
                        "args": {"thought": "Run the code.", "code": "import os"},
                        "id": "call_blocked_os",
                    }
                ],
            ),
            AIMessage(content="Nice to meet you, Alice!"),
        ])
    )

    mgr1 = AgentManager(llm=fake_llm)
    res = mgr1.process_query(query="My name is Alice.", db=db, session_id=sess.id)
    assert res["success"] is True
    assert "Alice" in res["synthesis"]

    mgr2 = AgentManager(llm=ToolCapableFakeLLM(messages=iter([AIMessage(content="Your name is Alice.")])))
    history = mgr2._load_history(db, sess.id)
    assert any("Alice" in m.content for m in history)
