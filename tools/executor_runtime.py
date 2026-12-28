"""Run-private Codex instructions and a pinned, package-external Python runtime."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile


class RuntimePreflightError(RuntimeError):
    pass


def runtime_record(root: Path, config: dict) -> dict:
    configured = config.get('defaults', {}).get('executor_python_venv')
    if not configured:
        raise RuntimePreflightError('Missing executor_python_venv in config.toml')
    venv = Path(configured).expanduser().absolute()
    if venv.resolve().is_relative_to(root.resolve()):
        raise RuntimePreflightError('executor_python_venv must be outside the package')
    python = venv / 'bin/python'
    if not (venv / 'pyvenv.cfg').is_file() or not os.access(python, os.X_OK):
        raise RuntimePreflightError(f'Missing executor venv: {venv}')
    requirements = root / 'requirements-executor.txt'
    pins = dict(line.split('==', 1) for line in requirements.read_text().splitlines()
                if line and not line.startswith('#'))
    probe = subprocess.run(
        [str(python), '-I', '-B', '-c',
         'import importlib,json,sys; names=' + repr(list(pins)) + '; '
         'print(json.dumps({"python_version":sys.version.split()[0],'
         '"packages":{n:importlib.import_module(n).__version__ for n in names}}))'],
        capture_output=True, text=True, timeout=60,
    )
    if probe.returncode:
        raise RuntimePreflightError('Executor venv import failed: ' + (probe.stderr.strip().splitlines() or ['unknown error'])[-1])
    record = json.loads(probe.stdout)
    if tuple(map(int, record['python_version'].split('.')[:2])) < (3, 11):
        raise RuntimePreflightError('Executor Python must be >= 3.11')
    for name, version in pins.items():
        if record['packages'][name] != version:
            raise RuntimePreflightError(f'Executor package mismatch: {name} requires {version}, found {record["packages"][name]}')
    return {**record, 'venv': str(venv), 'interpreter': str(python),
            'requirements_sha256': hashlib.sha256(requirements.read_bytes()).hexdigest()}


def paper_preflight(root: Path, config: dict) -> dict:
    """Fail before any run directory or paid request is created."""
    for executable in ('latexmk', 'pdflatex', 'pdfinfo'):
        if shutil.which(executable) is None:
            raise RuntimePreflightError(f'Missing executable: {executable}')
    python = root / '.venv/bin/python'
    if not os.access(python, os.X_OK):
        raise RuntimePreflightError('Missing .venv/bin/python. Run `uv sync --locked` in the WiScientist directory.')
    for package in ('fitz', 'pypdf'):
        probe = subprocess.run([str(python), '-I', '-B', '-c', f'import {package}'],
                               capture_output=True, text=True, timeout=30)
        if probe.returncode:
            raise RuntimePreflightError(f'Missing or unusable {package} in .venv')
    return runtime_record(root, config)


def isolated_codex(run_dir: Path, command: list[str], record: dict,
                   inherited: dict[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
    """Fresh home per invocation; never read/copy authentication contents.

    Auto AGENTS discovery is disabled; only this run's AGENTS is explicitly
    inserted. Untrusted project config, plugins, host/bundled skills, MCP,
    hooks, memory and host dependency discovery cannot add instructions.
    The native model/reasoning/approval/sandbox arguments are left intact.
    """
    inherited = dict(os.environ if inherited is None else inherited)
    run_dir = run_dir.resolve()
    agents = run_dir / 'AGENTS.md'
    if not agents.is_file() or agents.is_symlink():
        raise RuntimePreflightError('Missing regular run AGENTS.md')
    private = run_dir / '.executor'
    if private.is_symlink():
        raise RuntimePreflightError('Unsafe .executor symlink')
    private.mkdir(mode=0o700, exist_ok=True)
    session = Path(tempfile.mkdtemp(prefix='session-', dir=private))
    codex_home = session / 'codex-home'
    codex_home.mkdir(mode=0o700)
    auth = Path(inherited.get('CODEX_HOME', str(Path.home() / '.codex'))) / 'auth.json'
    if not auth.is_file():
        raise RuntimePreflightError('Missing existing Codex auth.json (contents not inspected)')
    (codex_home / 'auth.json').symlink_to(auth.absolute())
    shell_home = session / 'zsh'
    shell_home.mkdir()
    venv = record['venv']
    path = os.pathsep.join([str(Path(venv) / 'bin'), '/opt/homebrew/bin',
                           '/Library/TeX/texbin', '/usr/local/bin', '/usr/bin',
                           '/bin', '/usr/sbin', '/sbin'])
    # Also keep an explicitly requested zsh -l from undoing the fixed PATH.
    profile = f'export PATH={shlex.quote(path)}\nexport VIRTUAL_ENV={shlex.quote(venv)}\n'
    (shell_home / '.zshenv').write_text(profile)
    (shell_home / '.zprofile').write_text(profile)
    env = {key: inherited[key] for key in ('HOME', 'USER', 'LOGNAME', 'TMPDIR', 'LANG', 'LC_ALL') if key in inherited}
    env.update(PATH=path, VIRTUAL_ENV=venv, WARA_EXECUTOR_VENV=venv,
               ZDOTDIR=str(shell_home), CODEX_HOME=str(codex_home), SHELL='/bin/zsh',
               PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    overrides = {
        'project_doc_max_bytes': 0,
        'project_doc_fallback_filenames': [],
        'project_root_markers': ['.git'],
        'developer_instructions': ('Run-local AGENTS.md (' + str(agents) + '):\n' + agents.read_text()
            + '\nExecutor runtime: use python3 from the fixed PATH (' + record['interpreter']
            + '). Do not create another virtual environment or install/upgrade packages. '
            'Report a missing dependency to the operator. Only run-local contracts govern this work; '
            'do not discover or read external skills, plugins or AGENTS.md files.'),
        'skills.bundled.enabled': False,
        'skills.include_instructions': False,
        'features.skip_host_skill_discovery': True,
        'mcp_servers': {},
        'plugins': {},
        'include_apps_instructions': False,
        'allow_login_shell': False,
        'shell_environment_policy.inherit': 'none',
        'shell_environment_policy.set': env,
        'projects': {str(run_dir): {'trust_level': 'untrusted'}},
    }
    for feature in ('plugins', 'remote_plugin', 'recommended_plugins', 'apps',
                    'skill_search', 'skill_mcp_dependency_install', 'hooks',
                    'memories', 'shell_snapshot', 'workspace_dependencies',
                    'multi_agent', 'browser_use', 'computer_use'):
        overrides['features.' + feature] = False
    def toml(value):
        if isinstance(value, dict):
            return '{' + ', '.join(json.dumps(k) + ' = ' + toml(v) for k, v in value.items()) + '}'
        return json.dumps(value, ensure_ascii=False)
    flags = ['--strict-config']
    for key, value in overrides.items():
        flags += ['-c', key + '=' + toml(value)]
    index = command.index('exec')
    argv = command[:index] + flags + command[index:index + 1] + ['--ignore-user-config', '--ignore-rules'] + command[index + 1:]
    return argv, env
