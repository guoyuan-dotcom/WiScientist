# Opt-in per-launch environment, selected with ZDOTDIR and WARA_EXECUTOR_VENV.
# macOS /etc/zprofile runs path_helper, which otherwise puts /usr/bin/python3
# ahead of the selected virtual environment in Codex's login-shell commands.
if [[ -n "${WARA_EXECUTOR_VENV:-}" && -x "$WARA_EXECUTOR_VENV/bin/python3" ]]; then
    export VIRTUAL_ENV="$WARA_EXECUTOR_VENV"
    export PATH="$WARA_EXECUTOR_VENV/bin:$PATH"
fi
