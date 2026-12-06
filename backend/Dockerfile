FROM ghcr.io/astral-sh/uv:0.9.24 AS uv
FROM docker:28-cli AS docker-cli

FROM node:22.18.0-bookworm-slim AS bloxchain-runner
WORKDIR /runner
COPY --from=bloxchain package.json package-lock.json ./
RUN npm ci --omit=dev
COPY --from=bloxchain agent-vault.mjs signed-meta.mjs sign-paid-question.mjs configure-paid-questions.mjs hedera-testnet-deployment.json ./
COPY --from=bloxchain contracts/AgentDepositVault.sol ./contracts/

FROM node:22.18.0-bookworm-slim AS x402-runner
WORKDIR /facilitator
COPY facilitator/package*.json ./
RUN npm ci --omit=dev --ignore-scripts
COPY facilitator/server.mjs ./

FROM python:3.12-slim AS opencode
ARG TARGETARCH
RUN python - <<'PYTHON'
import hashlib
import io
import os
import tarfile
from pathlib import Path
from urllib.request import urlopen

builds = {
    "arm64": ("arm64", "7900818a6a98881edbbadab4b7525940eff3b9750040c200481f9f56cacee405"),
    "amd64": ("x64", "13a8fb2978302071b86f9d7e00da9c8895f9cd846978379c3bdc6a5333536c9b"),
}
arch, expected = builds[os.environ["TARGETARCH"]]
url = f"https://github.com/anomalyco/opencode/releases/download/v1.19.3/opencode-linux-{arch}.tar.gz"
with urlopen(url, timeout=90) as response:
    bundle = response.read()
if hashlib.sha256(bundle).hexdigest() != expected:
    raise ValueError("Unexpected OpenCode release checksum")
with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as archive:
    content = next(item for item in archive.getmembers() if item.isfile() and Path(item.name).name == "opencode")
    Path("/usr/local/bin/opencode").write_bytes(archive.extractfile(content).read())
Path("/usr/local/bin/opencode").chmod(0o755)
PYTHON

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libatomic1 && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=opencode /usr/local/bin/opencode /usr/local/bin/opencode
COPY --from=bloxchain-runner /usr/local/bin/node /usr/local/bin/node
COPY --from=bloxchain-runner /runner /opt/lookout-bloxchain
COPY --from=x402-runner /facilitator /opt/lookout-x402
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY lookout ./lookout
RUN useradd --uid 10001 --user-group --create-home --shell /usr/sbin/nologin lookout \
    && mkdir /data && chown 10001:10001 /data
USER lookout
EXPOSE 8000
CMD ["uvicorn", "lookout.api:app", "--host", "0.0.0.0", "--port", "8000"]
