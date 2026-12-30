#!/usr/bin/env bash
# bash 4 で入った書き方を、PATH の bash で使う
[ "$(uname -s)" != Darwin ] || PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
d=$(mktemp -d "${TMPDIR:-/tmp}/osdiff.XXXXXX") && cd "$d" || exit 1
trap 'rm -rf "$d"' EXIT
try() { if bash -c "$2" >/dev/null 2>&1; then echo "$1: 使える"; else echo "$1: 使えない"; fi; }
try '連想配列(declare -A)' 'declare -A m && m[a]=1'
try 'mapfile' 'mapfile -t a </dev/null'
try '${x,,}' 'x=A; [ "${x,,}" = a ]'
