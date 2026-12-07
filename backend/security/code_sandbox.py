import ast
import json
import os
import resource
import subprocess
import sys
from typing import Any

ALLOWED_MODULES = {
    "pandas",
    "numpy",
    "plotly",
    "sklearn",
    "math",
    "statistics",
}

FORBIDDEN_ATTRS = {
    "os",
    "sys",
    "subprocess",
    "system",
    "popen",
    "environ",
    "io",
    "builtins",
}

FORBIDDEN_NAMES = {
    "eval",
    "exec",
    "open",
    "compile",
    "getattr",
    "globals",
    "vars",
}

RUNNER_SCRIPT = """
import io
import json
import sys
import builtins

payload = json.loads(sys.stdin.read())
code = payload.get("code", "")
datasets = payload.get("datasets", {})

allowed = {
    "pandas",
    "numpy",
    "plotly",
    "sklearn",
    "math",
    "statistics",
}

real_import = builtins.__import__

def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if root not in allowed:
        raise ImportError(f"Import of '{name}' is not allowed")
    return real_import(name, globals, locals, fromlist, level)

safe_builtins = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "print": print,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "Exception": Exception,
    "ValueError": ValueError,
    "KeyError": KeyError,
    "TypeError": TypeError,
    "__import__": safe_import,
}

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px

loaded_dfs = {}
for name, path in datasets.items():
    loaded_dfs[name] = pd.read_csv(path)

figures = []

def save_fig(fig):
    if hasattr(fig, "to_json"):
        figures.append(fig.to_json())

exec_globals = {
    "__builtins__": safe_builtins,
    "pd": pd,
    "np": np,
    "go": go,
    "px": px,
    "datasets": loaded_dfs,
    "save_fig": save_fig,
}
if len(loaded_dfs) == 1:
    only_df = next(iter(loaded_dfs.values()))
    exec_globals["df"] = only_df

stdout_buf = io.StringIO()
old_stdout = sys.stdout
sys.stdout = stdout_buf

result = {"ok": True, "output": "", "error": None, "figures": []}
try:
    exec(code, exec_globals, exec_globals)
    for val in exec_globals.values():
        if isinstance(val, go.Figure):
            fig_json = val.to_json()
            if fig_json not in figures:
                figures.append(fig_json)
    result["output"] = stdout_buf.getvalue()
    result["figures"] = figures
except Exception as exc:
    result["ok"] = False
    result["output"] = stdout_buf.getvalue()
    result["error"] = f"{type(exc).__name__}: {exc}"
finally:
    sys.stdout = old_stdout

print(json.dumps(result))
"""


def _validate_ast(code: str) -> str | None:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"SyntaxError: {exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in FORBIDDEN_ATTRS:
                return f"Unsafe attribute access '{node.attr}' is not allowed"
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                return f"Unsafe name '{node.id}' is not allowed"
    return None


def _limit_resources():
    one_gib = 1024 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (one_gib, one_gib))


def run_in_sandbox(
    code: str,
    datasets: dict[str, str] | None = None,
    timeout_seconds: int = 10,
) -> dict[str, Any]:
    ast_error = _validate_ast(code)
    if ast_error:
        return {
            "ok": False,
            "output": "",
            "error": ast_error,
            "figures": [],
        }

    clean_env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
    }
    payload = json.dumps({
        "code": code,
        "datasets": datasets or {},
    })

    try:
        proc = subprocess.run(
            [sys.executable, "-c", RUNNER_SCRIPT],
            input=payload,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            env=clean_env,
            preexec_fn=_limit_resources,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "output": "",
            "error": f"Execution timed out after {timeout_seconds}s",
            "figures": [],
        }

    if proc.returncode != 0 and not proc.stdout.strip():
        err_msg = proc.stderr.strip() or f"Sandbox exited with code {proc.returncode}"
        return {
            "ok": False,
            "output": "",
            "error": err_msg,
            "figures": [],
        }

    try:
        lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
        return json.loads(lines[-1])
    except Exception as exc:
        return {
            "ok": False,
            "output": proc.stdout,
            "error": f"Invalid sandbox output: {exc}",
            "figures": [],
        }
