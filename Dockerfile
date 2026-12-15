# The checkout with its toolchain, the built binary, the Python environments and RealVuln at the pinned commit:
#   docker build -t amr-plus .
#   docker run --rm amr-plus results/regenerate.sh
FROM rust:1.97-bookworm
RUN rustup toolchain install 1.97 --profile minimal --component clippy,rustfmt
# The output of the Grep tool depends on the ripgrep version, and the golden tests compare it byte for byte.
RUN cargo +1.97 install ripgrep --version 15.2.0 --locked
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /usr/local/bin/
RUN git config --system --add safe.directory '*'
RUN git clone -q https://github.com/kolega-ai/Real-Vuln-Benchmark /opt/realvuln \
  && git -C /opt/realvuln checkout -q 015244597a86d107f86f9574f9eda6d20928f156
WORKDIR /work/amr-plus
COPY evals/requirements.txt /opt/requirements.txt
# Python 3.11 for the runners (PY), Python 3.12 for the analysis (python3).
RUN uv python install 3.11 3.12 \
  && uv venv -p 3.11 /opt/runners && VIRTUAL_ENV=/opt/runners uv pip install -r /opt/requirements.txt \
  && uv venv -p 3.12 /opt/analysis && VIRTUAL_ENV=/opt/analysis uv pip install numpy==2.5.5 matplotlib==3.11.2
ENV PATH=/opt/analysis/bin:$PATH PY=/opt/runners/bin/python RV=/opt/realvuln PYTHONDONTWRITEBYTECODE=1
COPY . .
RUN cargo +1.97 build --release --locked -p amr-cli
