#!/bin/bash
set -e

# Docker entrypoint script for md2cf
# All commands are handled through the md2cf CLI.

# ---------------------------------------------------------------------------
# Additional root CAs at runtime
#
# Mount PEM certificates (*.crt or *.pem) into $EXTRA_CA_CERTS_DIR (default
# /certs), e.g.  -v /path/to/rootCA.crt:/certs/rootCA.crt:ro
# They are appended to the system bundle in a temporary file, and
# REQUESTS_CA_BUNDLE / SSL_CERT_FILE / CURL_CA_BUNDLE point to it. This works
# for the non-root user and with a read-only image filesystem (needs /tmp).
# ---------------------------------------------------------------------------
add_extra_ca_certs() {
    local dir="${EXTRA_CA_CERTS_DIR:-/certs}"
    [ -d "$dir" ] || return 0

    local certs=()
    local f
    shopt -s nullglob
    for f in "$dir"/*.crt "$dir"/*.pem; do
        [ -f "$f" ] && certs+=("$f")
    done
    shopt -u nullglob
    [ ${#certs[@]} -gt 0 ] || return 0

    local base="${SYSTEM_CA_BUNDLE:-/etc/ssl/certs/ca-certificates.crt}"
    local bundle
    bundle="$(mktemp "${TMPDIR:-/tmp}/md2cf-ca-bundle.XXXXXX")"
    {
        cat "$base"
        for f in "${certs[@]}"; do
            if ! grep -q "BEGIN CERTIFICATE" "$f"; then
                echo "md2cf: $f is not a PEM certificate (convert DER with: openssl x509 -inform der -in cert.cer -out cert.crt)" >&2
                exit 1
            fi
            echo
            cat "$f"
        done
    } > "$bundle"

    export REQUESTS_CA_BUNDLE="$bundle" SSL_CERT_FILE="$bundle" CURL_CA_BUNDLE="$bundle"
    echo "md2cf: added ${#certs[@]} CA certificate(s) from $dir" >&2
}

add_extra_ca_certs

# If no arguments provided, show help
if [ $# -eq 0 ]; then
    exec md2cf --help
fi

# If first argument doesn't start with a dash and is not "md2cf", prepend "md2cf"
if [[ "$1" != -* ]] && [ "$1" != "md2cf" ]; then
    # Arguments like "api", "publish", "convert", etc.
    exec md2cf "$@"
fi

# If first argument is "md2cf", execute as-is
if [ "$1" = "md2cf" ]; then
    exec "$@"
fi

# For arguments starting with dash (like --help), pass to md2cf
exec md2cf "$@"
