# Learner laboratory: NumPy + PyTorch (CPU) + ONNX runtime, no network at run time.
# Build from the repository root:  docker build -f infra/docker/lab.Dockerfile -t asso-lab:local .
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

WORKDIR /opt/asso
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# CPU-only torch wheel from the official index (PRD: CPU is the base path).
RUN python -m pip install -e ".[lab,runtime]" \
        --extra-index-url https://download.pytorch.org/whl/cpu

RUN groupadd --gid 10001 learner \
    && useradd --uid 10001 --gid 10001 --home-dir /workspace --shell /bin/bash learner \
    && mkdir -p /workspace \
    && chown learner:learner /workspace
USER learner
WORKDIR /workspace

# The compose override runs it read-only with /workspace as the only writable path.
CMD ["tail", "-f", "/dev/null"]
