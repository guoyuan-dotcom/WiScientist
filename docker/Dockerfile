# Build from the requirements/ directory only.
ARG CODEX_BASE=docker/sandbox-templates:codex
FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
FROM ubuntu:26.04 AS runtime
RUN apt-get update -o APT::Update::Error-Mode=any && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates libllvm18 libatomic1 libgomp1 && \
    rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/wiscientist/python \
    VIRTUAL_ENV=/opt/wiscientist/venv
RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install --no-bin 3.11.18 && uv venv --python 3.11.18 "$VIRTUAL_ENV"
COPY wiscientist-sandbox.lock /opt/wiscientist/requirements.lock
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip sync --python "$VIRTUAL_ENV/bin/python" --link-mode copy --only-binary :all: \
        /opt/wiscientist/requirements.lock && uv pip check --python "$VIRTUAL_ENV/bin/python"

FROM runtime AS evidence
ENV PATH="/opt/wiscientist/venv/bin:${PATH}" \
    MPLBACKEND=Agg PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
WORKDIR /workspace
USER 1000:1000
CMD ["python", "--version"]

FROM ${CODEX_BASE} AS codex
USER root
RUN apt-get update -o APT::Update::Error-Mode=any && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libllvm18 libatomic1 libgomp1 latexmk texlive-latex-extra texlive-publishers \
        texlive-fonts-recommended texlive-science poppler-utils && \
    rm -rf /var/lib/apt/lists/*
COPY --from=runtime /opt/wiscientist /opt/wiscientist
ENV PATH="/opt/wiscientist/venv/bin:${PATH}" \
    VIRTUAL_ENV=/opt/wiscientist/venv UV_PYTHON_INSTALL_DIR=/opt/wiscientist/python \
    MPLBACKEND=Agg PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
USER agent
RUN codex --version && kpsewhich IEEEtran.cls && python -c "import cvxpy, mitsuba"
