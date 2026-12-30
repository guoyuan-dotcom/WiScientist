"""Executor adapters: one interface, several coding-agent CLIs.

run(prompt, workdir, spec) -> Receipt

Supported executors
  codex  : OpenAI Codex CLI (default). Same template as v0.6:
           codex -m <model> -c model_reasoning_effort="<effort>" -a never -s <sandbox> -C <workdir>
                 -c sandbox_workspace_write.network_access=<true|false> [--search]
                 exec --ephemeral --skip-git-repo-check --json -        (prompt on stdin)
  claude : Claude Code CLI, headless (`claude -p ... --output-format json`)
  stub   : offline executor for tests; replays canned outputs

Every call writes a receipt (argv, timing, token usage, cost when the CLI
reports one, exit code, stdout/stderr paths) under <workdir>/receipts/.
Nothing here reads .env; API keys in the environment are stripped so each
CLI uses its own login.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field, asdict, replace
from pathlib import Path
from typing import Optional

CODEX_APP_BINARY = "/Applications/ChatGPT.app/Contents/Resources/codex"   # the copy bundled with the ChatGPT app (v0.6 uses it)
DEFAULT_MODEL = {"codex": "gpt-6-astra", "claude": "opus", "stub": "stub"}


def find_codex(explicit: str = "") -> str:
    """Path of the Codex CLI: an explicit path, then $CODEX_BIN, then PATH, then the ChatGPT app copy."""
    for cand in (explicit, os.environ.get("CODEX_BIN", ""), shutil.which("codex.exe" if os.name == "nt" else "codex") or "", CODEX_APP_BINARY):
        if cand and Path(cand).exists():
            return cand
    return explicit or "codex"


@dataclass
class ExecutorSpec:
    name: str = "codex"                     # codex | claude | stub
    model: str = ""                         # empty -> DEFAULT_MODEL[name]
    reasoning_effort: str = "high"          # codex only
    sandbox: str = "workspace-write"        # codex only: workspace-write | read-only
    network: bool = True                    # codex: sandbox_workspace_write.network_access; claude: WebFetch allowed
    search: bool = True                     # codex: --search (web search tool)
    codex_bin: str = ""                     # codex only; resolved by find_codex()
    max_turns: int = 40                     # claude only
    max_budget_usd: float = 4.0             # claude only
    allowed_tools: str = "Read,Write,Edit,WebSearch,WebFetch"   # claude only
    disallowed_tools: str = "Bash"          # claude only
    permission_mode: str = "dontAsk"        # claude only: dontAsk | acceptEdits | bypassPermissions
    timeout_s: int = 3600
    stub_outputs: dict = field(default_factory=dict)   # stub: {stage: text}
    extra_args: list = field(default_factory=list)

    def __post_init__(self):
        if self.sandboxed and not self.model:
            from config_loader import load_codex_config
            self.model = load_codex_config().model or ""
        if not self.model:
            self.model = DEFAULT_MODEL.get(self.name, "")

    @property
    def sandboxed(self) -> bool:
        return sys.platform == "linux" and self.name == "codex"

    def with_(self, **kw) -> "ExecutorSpec":
        return ExecutorSpec(**{**self.__dict__, **kw})


@dataclass
class Receipt:
    executor: str
    model: str
    argv: list
    started_at: str
    elapsed_s: float
    returncode: int
    cost_usd: Optional[float]
    result_text: str
    stdout_path: str
    stderr_path: str
    stage: str = ""
    usage: dict = field(default_factory=dict)
    session_id: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _agent_config(spec: ExecutorSpec):
    """Keep Discovery's stage permissions, timeouts and explicit CLI overrides."""
    from config_loader import load_codex_config
    config = load_codex_config()
    command = list(config.command)
    if spec.codex_bin:
        command[0] = spec.codex_bin
    if spec.sandbox not in ("read-only", "workspace-write"):
        raise ValueError(f"Unknown Discovery sandbox mode: {spec.sandbox}")
    if "-s" not in command:
        raise ValueError("Discovery requires -s in the Codex command template")
    command[command.index("-s") + 1] = spec.sandbox
    if not spec.search:
        command = [arg for arg in command if arg not in ("{search_flag}", "--search")]
    command[-1:-1] = spec.extra_args
    return replace(config, command=command, model=spec.model, reasoning_effort=spec.reasoning_effort,
                   network=config.network and spec.network, timeout_seconds=spec.timeout_s)


def prompt_workdir(spec: ExecutorSpec, workdir: Path) -> str:
    if spec.sandboxed:
        from config_loader import load_sandbox_config
        return str(load_sandbox_config().guest_workspace)
    return str(workdir)


def build_argv(spec: ExecutorSpec, prompt: str, workdir: Path) -> tuple[list, Optional[str]]:
    """Return (argv, stdin_text). Codex takes the prompt on stdin; Claude as an argument."""
    if spec.sandboxed:
        from config_loader import load_sandbox_config
        return _agent_config(spec).build_command(load_sandbox_config().guest_workspace), prompt
    if spec.name == "codex":
        argv = [
            find_codex(spec.codex_bin),
            "-m", spec.model,
            "-c", f'model_reasoning_effort="{spec.reasoning_effort}"',
            "-a", "never",
            "-s", spec.sandbox,
            "-C", str(workdir),
            "-c", f"sandbox_workspace_write.network_access={'true' if spec.network else 'false'}",
        ]
        if spec.search:
            argv.append("--search")
        argv += ["exec", "--ephemeral", "--skip-git-repo-check", "--json", "-"] + list(spec.extra_args)
        return argv, prompt
    if spec.name == "claude":
        argv = [
            "claude", "-p", prompt,
            "--output-format", "json",
            "--permission-mode", spec.permission_mode,
            "--max-turns", str(spec.max_turns),
            "--max-budget-usd", f"{spec.max_budget_usd:.2f}",
            "--model", spec.model,
        ]
        allowed = spec.allowed_tools
        disallowed = spec.disallowed_tools
        if not spec.network:
            allowed = ",".join(t for t in allowed.split(",") if t and t not in ("WebFetch", "WebSearch"))
            disallowed = ",".join(sorted(set((disallowed.split(",") if disallowed else []) + ["WebFetch", "WebSearch"]) - {""}))
        if allowed:
            argv += ["--allowedTools", allowed]
        if disallowed:
            argv += ["--disallowedTools", disallowed]
        argv += list(spec.extra_args)
        return argv, None
    if spec.name == "stub":
        return ["stub"], prompt
    raise ValueError(f"unknown executor {spec.name}")


def _parse_claude_json(stdout: str) -> tuple[str, Optional[float], dict, dict]:
    """Claude prints one JSON object (or, defensively, several lines)."""
    obj = None
    try:
        obj = json.loads(stdout)
    except json.JSONDecodeError:
        for line in stdout.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
    if not obj:
        return stdout, None, {}, {}
    return obj.get("result") or "", obj.get("total_cost_usd"), obj.get("usage") or {}, obj


def _codex_cost(usage: dict) -> Optional[float]:
    """Codex reports tokens, not money. Optional prices per million tokens: CODEX_PRICE_IN, CODEX_PRICE_OUT."""
    try:
        pin, pout = float(os.environ.get("CODEX_PRICE_IN", "")), float(os.environ.get("CODEX_PRICE_OUT", ""))
    except ValueError:
        return None
    if not usage:
        return None
    return round((usage.get("input_tokens", 0) * pin + usage.get("output_tokens", 0) * pout) / 1e6, 4)


def _parse_codex_json(stdout: str) -> tuple[str, Optional[float], dict, str]:
    """Codex --json streams JSONL events.

    Current format: {"type":"thread.started","thread_id":...}
                    {"type":"item.completed","item":{"type":"agent_message","text":...}}
                    {"type":"turn.completed","usage":{"input_tokens":..,"cached_input_tokens":..,"output_tokens":..}}
    Older format:   {"msg":{"type":"agent_message","message":...}}
    The last agent message is the result; usage is summed over turns.
    """
    result, usage, session = "", {}, ""
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if t == "thread.started":
            session = ev.get("thread_id") or ""
        elif t == "item.completed":
            item = ev.get("item") or {}
            if item.get("type") == "agent_message" and item.get("text"):
                result = item["text"]
        elif t == "turn.completed":
            for k, v in (ev.get("usage") or {}).items():
                if isinstance(v, (int, float)):
                    usage[k] = usage.get(k, 0) + v
        else:
            msg = ev.get("msg") or {}
            if msg.get("type") in ("agent_message", "assistant_message"):
                result = msg.get("message") or msg.get("text") or result
    return result, _codex_cost(usage), usage, session


def _child_env(spec: ExecutorSpec) -> dict:
    """Strip API keys so each CLI uses its own login (v0.6 does the same for Codex)."""
    env = dict(os.environ)
    for key in list(env):
        up = key.upper()
        if spec.name == "codex" and (up.startswith(("OPENAI_", "AZURE_OPENAI_")) or "API_KEY" in up
                                     or "AUTH_TOKEN" in up or "ACCESS_TOKEN" in up):
            env.pop(key)
        elif spec.name == "claude" and up.startswith("OPENAI_"):
            env.pop(key)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_sbx(prompt: str, workdir: Path, spec: ExecutorSpec, stage: str):
    from config_loader import load_sandbox_config
    from runtime.codex_runner import CodexRunError, run_codex
    from runtime.workspace import StagedWorkspace
    from sandbox import SbxSession

    config = _agent_config(spec)
    with tempfile.TemporaryDirectory(prefix="wi-discovery-") as td:
        root = Path(td).resolve()
        workspace = StagedWorkspace(workdir.resolve(), root)
        sandbox = load_sandbox_config().build_spec(workspace_id=stage or "discovery", primary_workspace=root)
        error = None
        with SbxSession(sandbox) as session:
            try:
                result = run_codex(prompt, cwd=root, config=config, session=session, on_output=lambda *_: None)
            except CodexRunError as exc:
                if exc.result is None:
                    raise
                result, error = exc.result, exc
        # Scoring and retitling return text only. Discard all file writes.
        if spec.sandbox == "workspace-write" and error is None:
            workspace.publish(sandbox)
        return result, error


def run(prompt: str, workdir: Path, spec: ExecutorSpec, stage: str = "") -> Receipt:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    rdir = workdir / "receipts"
    rdir.mkdir(exist_ok=True)
    tag = f"{stage or 'call'}_{time.strftime('%Y%m%dT%H%M%S')}"
    out_path, err_path = rdir / f"{tag}.stdout", rdir / f"{tag}.stderr"
    if not spec.sandboxed:
        argv, stdin_text = build_argv(spec, prompt, workdir)
    started, t0 = _now(), time.time()
    usage, session = {}, ""

    if spec.name == "stub":
        text = spec.stub_outputs.get(stage) or spec.stub_outputs.get("*") or ""
        out_path.write_text(text, encoding="utf-8")
        err_path.write_text("", encoding="utf-8")
        rc, cost, result = 0, 0.0, text
    elif spec.sandboxed:
        call, error = _run_sbx(prompt, workdir, spec, stage)
        argv, rc, result = call.argv, call.returncode, call.result_text
        stderr = call.stderr
        if error:
            rc = rc or 1
            stderr += f"\n{error.kind}: {error}\n"
            result = ""
        session = call.thread_id or ""
        usage = {k: v for k, v in call.usage.items() if isinstance(v, (float, int))}
        cost = usage.get("cost_usd", _codex_cost(usage))
        out_path.write_text(call.stdout, encoding="utf-8")
        err_path.write_text(stderr, encoding="utf-8")
    else:
        try:
            proc = subprocess.run(argv, input=stdin_text, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  cwd=str(workdir), timeout=spec.timeout_s, env=_child_env(spec))
            stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = f"timeout after {spec.timeout_s}s\n"
            rc = -1
        except FileNotFoundError as exc:
            stdout, stderr, rc = "", f"executor not found: {exc}\n", 127
        out_path.write_text(stdout, encoding="utf-8")
        err_path.write_text(stderr, encoding="utf-8")
        if spec.name == "claude":
            result, cost, usage, _ = _parse_claude_json(stdout)
        else:
            result, cost, usage, session = _parse_codex_json(stdout)

    receipt = Receipt(
        executor=spec.name, model=spec.model,
        argv=[a if len(a) < 200 else a[:200] + "...<truncated prompt>" for a in argv],
        started_at=started, elapsed_s=round(time.time() - t0, 1), returncode=rc,
        cost_usd=cost, result_text=result, stdout_path=str(out_path), stderr_path=str(err_path),
        stage=stage, usage=usage, session_id=session,
    )
    (rdir / f"{tag}.receipt.json").write_text(receipt.to_json(), encoding="utf-8")
    return receipt


def shell_preview(spec: ExecutorSpec, workdir: Path) -> str:
    argv, _ = build_argv(spec, "<PROMPT>", Path(workdir))
    return " ".join(shlex.quote(a) for a in argv)
