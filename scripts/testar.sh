#!/bin/sh
# Roda os testes num container Linux com o HA do servidor.
set -e
cd "$(dirname "$0")/.."
docker build -q -f Dockerfile.test -t assist-harness-test . >/dev/null
docker run --rm -v "$(pwd -W 2>/dev/null || pwd):/app" assist-harness-test -q -p no:cacheprovider "$@"
