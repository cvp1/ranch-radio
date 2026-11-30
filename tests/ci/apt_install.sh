#!/usr/bin/env bash
# CI: install system packages on a hosted runner.
#   bash tests/ci/apt_install.sh PACKAGE...
# `apt-get update` fails when ANY repository the runner image lists does not
# answer, including ones these packages never come from. On 2026-11-30 a
# shard died in setup because packages.microsoft.com answered 403, before a
# single test ran. So the update may fail: it is tried twice, and then a
# warning says so. The install decides: it fails, loudly, if the lists the
# update did get cannot supply a package.
set -u
[[ $# -gt 0 ]] || { echo "usage: apt_install.sh PACKAGE..." >&2; exit 2; }
if ! sudo apt-get update -qq; then
  sleep "${RR_APT_RETRY_S:-5}"
  sudo apt-get update -qq ||
    echo "::warning::apt-get update reported errors (above); installing from the package lists it did get"
fi
exec sudo apt-get install -y -qq "$@"
