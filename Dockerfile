# Multi-stage Dockerfile for md2cf REST API

# Stage 1: Builder
FROM python:3.12-slim AS builder

WORKDIR /build

# Install build dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    gcc \
    python3-dev \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Optional build-time root CAs (e.g. for a TLS-intercepting proxy while pip downloads):
# put *.crt files (PEM) into rootfs/usr/local/share/ca-certificates/ before building.
COPY rootfs /

# Update CA certificates
RUN update-ca-certificates

# Configure Python to use system CA bundle
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    CURL_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

# Packages come from the default index (PyPI). To use a mirror, pass it at build time:
#   docker build --build-arg PIP_INDEX_URL=https://mirror.example/simple .
ARG PIP_INDEX_URL

# Copy application files
COPY pyproject.toml README.md ./
COPY md2cf/ ./md2cf/

# Install dependencies (not in editable mode for multi-stage build)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir ".[rest]" && \
    pip install --no-cache-dir gunicorn && \
    pip install --no-cache-dir pip-system-certs

# Stage 2: Runtime
FROM python:3.12-slim

LABEL maintainer="your.email@example.com"
LABEL description="md2cf REST API - Markdown to Confluence converter"
LABEL version="0.1.0"

# Install CA certificates package
RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# Build-time root CAs (see builder stage) are baked into the system trust store
COPY rootfs/usr/local/share/ca-certificates/ /usr/local/share/ca-certificates/

# Update CA certificates
RUN update-ca-certificates

# Python (requests, urllib, ssl) uses the system bundle. Root CAs mounted at
# runtime into /certs are appended by the entrypoint (see docker-entrypoint.sh).
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    CURL_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    EXTRA_CA_CERTS_DIR=/certs

# Create non-root user
RUN useradd -m -u 1000 -s /bin/bash md2cf && \
    mkdir -p /app && \
    chown -R md2cf:md2cf /app

WORKDIR /app

# Copy Python packages from builder (includes installed md2cf package)
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy entrypoint script
COPY --chown=md2cf:md2cf docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Create directory for CLI workspace
RUN mkdir -p /workspace && chown md2cf:md2cf /workspace
VOLUME /workspace

# Switch to non-root user
USER md2cf

# Expose port (for REST API mode)
EXPOSE 8000

# Health check (only relevant in REST API mode)
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import os, requests; requests.get('http://localhost:%s/health' % os.environ.get('PORT', '8000'), timeout=5).raise_for_status()" || exit 1

# Set entrypoint
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]

# Default command: Show help (use 'api' to start REST API server)
CMD ["--help"]
