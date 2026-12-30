"""WiScientist's Linux paper runtime, independent of host Python package pins."""
from __future__ import annotations

import hashlib
import importlib
import json
import shutil
import tempfile
from pathlib import Path

if __package__ == "runtime":
    from config_loader import load_sandbox_config
    from sandbox import DockerRunner, SandboxError, SandboxNetwork, SbxSession
else:
    from ..config_loader import load_sandbox_config
    from ..sandbox import DockerRunner, SandboxError, SandboxNetwork, SbxSession


PYTHON = "/opt/wiscientist/venv/bin/python"
LOCK = Path(__file__).resolve().parents[3] / "requirements/wiscientist-sandbox.lock"


def runtime_record() -> dict:
    """Freeze both image references and the expected guest package set in the ledger."""
    raw = LOCK.read_bytes()
    return {
        "interpreter": PYTHON,
        "requirements_sha256": hashlib.sha256(raw).hexdigest(),
        "packages": dict(line.split("==", 1) for line in raw.decode().splitlines() if line),
        "images": {name: load_sandbox_config(backend=name).image for name in ("sbx", "docker")},
    }


_PROBE = """
import hashlib, importlib.metadata, json, sys
from pathlib import Path
raw = Path('/opt/wiscientist/requirements.lock').read_bytes()
packages = {line.split('==')[0]: importlib.metadata.version(line.split('==')[0])
            for line in raw.decode().splitlines() if line}
print(json.dumps([sys.version_info[:2], hashlib.sha256(raw).hexdigest(), packages]))
"""


def check_runtime(runner: DockerRunner | SbxSession, record: dict) -> None:
    result = runner.run([PYTHON, "-I", "-B", "-c", _PROBE], timeout_s=60)
    if result.returncode:
        raise SandboxError("runtime", f"Python probe failed in {runner.spec.image}: {result.stderr[-1000:]}")
    if (record["images"][runner.spec.backend] != runner.spec.image or
            json.loads(result.stdout) != [[3, 11], record["requirements_sha256"], record["packages"]]):
        raise SandboxError("runtime", f"Runtime in {runner.spec.image} differs from the sandbox lock")


def paper_preflight() -> dict:
    """Check the host and both offline guests before starting a paid review."""
    for tool in ("git", "docker", "sbx", "pdfinfo"):
        if shutil.which(tool) is None:
            raise SandboxError("runtime", f"Missing executable: {tool}")
    for package in ("pymupdf", "pypdf"):
        try:
            importlib.import_module(package)
        except ImportError as exc:
            raise SandboxError("runtime", f"Controller cannot import {package}: {exc}") from exc
    record = runtime_record()
    with tempfile.TemporaryDirectory(prefix="wi-preflight-") as directory:
        work = Path(directory).resolve()
        docker = load_sandbox_config(backend="docker")
        check_runtime(DockerRunner(docker.build_spec(workspace_id="preflight", primary_workspace=work)), record)
    with tempfile.TemporaryDirectory(prefix="wi-preflight-") as directory:
        offline = load_sandbox_config(network=SandboxNetwork())
        with SbxSession(offline.build_spec(workspace_id="preflight", primary_workspace=Path(directory).resolve())) as session:
            check_runtime(session, record)
            probe = session.run(["sh", "-ec", "codex --version && latexmk -v && pdflatex --version"],
                                timeout_s=30)
            if probe.returncode:
                raise SandboxError("runtime", f"Codex or TeX probe failed: {probe.stderr[-1000:]}")
    return record


def replay(tree: Path, args: list[str], timeout_s: float):
    config = load_sandbox_config(backend="docker")
    spec = config.build_spec(workspace_id="evidence", primary_workspace=tree)
    return DockerRunner(spec).run([PYTHON, "-B", "-s", *args], timeout_s=timeout_s)


def compile_paper(work: Path, options: list[str], timeout_s: float):
    """Use the installed TeX distribution in a new offline sandbox."""
    config = load_sandbox_config(network=SandboxNetwork())
    spec = config.build_spec(workspace_id="latex", primary_workspace=work)
    with SbxSession(spec) as session:
        result = session.run(["latexmk", "-norc", "-no-shell-escape", *options],
                             timeout_s=timeout_s, max_output_bytes=8_000_000)
    spec.validate_paths()
    return result


def compile_discovery_tex(source: Path, timeout_s: float) -> bool:
    """Build a self-contained skeleton or cover without mounting the library."""
    with tempfile.TemporaryDirectory(prefix="wi-tex-") as td:
        work = Path(td).resolve()
        (work / "main.tex").write_bytes(source.read_bytes())
        result = compile_paper(work, ["-pdf", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
                               timeout_s)
        log = work / "main.log"
        if log.is_file():
            source.with_suffix(".log").write_bytes(log.read_bytes())
        pdf = work / "main.pdf"
        if result.returncode or not pdf.is_file():
            return False
        source.with_suffix(".pdf").write_bytes(pdf.read_bytes())
        return True
