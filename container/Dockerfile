# syntax=docker/dockerfile:1.7

ARG RUNTIME_BASE_IMAGE=debian:bookworm-slim
FROM ${RUNTIME_BASE_IMAGE}

ARG PODIUM_VERSION
ARG BATON_VERSION
ARG CODEX_VERSION
ARG OPENCODE_VERSION

RUN test -n "${PODIUM_VERSION}" \
    && test -n "${BATON_VERSION}" \
    && test -n "${CODEX_VERSION}" \
    && test -n "${OPENCODE_VERSION}" \
    && apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates git openssh-client python3 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 conductor \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/conductor conductor \
    && install -d -o 10001 -g 10001 /data /run/conductor

COPY dist/podium/ /opt/conductor/podium/
COPY dist/baton/ /opt/conductor/baton/
COPY dist/providers/codex /opt/conductor/providers/codex
COPY dist/providers/opencode /opt/conductor/providers/opencode
COPY container/runtime-start /opt/conductor/bin/runtime-start
COPY container/runtime-contract.py /opt/conductor/bin/runtime-contract.py
COPY container/token-auth /opt/conductor/auth/token-auth

RUN chmod 0555 \
        /opt/conductor/podium/podium \
        /opt/conductor/baton/baton \
        /opt/conductor/providers/codex \
        /opt/conductor/providers/opencode \
        /opt/conductor/bin/runtime-start \
        /opt/conductor/bin/runtime-contract.py \
        /opt/conductor/auth/token-auth \
    && ln -s token-auth /opt/conductor/auth/codex \
    && ln -s token-auth /opt/conductor/auth/opencode \
    && PYTHONDONTWRITEBYTECODE=1 python3 /opt/conductor/bin/runtime-contract.py generate \
        --podium-version "${PODIUM_VERSION}" \
        --baton-version "${BATON_VERSION}" \
        --codex-version "${CODEX_VERSION}" \
        --opencode-version "${OPENCODE_VERSION}" \
    && chown -R root:root /opt/conductor \
    && chmod -R go-w /opt/conductor

ENV PATH="/opt/conductor/providers:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001:10001
ENTRYPOINT ["/opt/conductor/bin/runtime-start"]
