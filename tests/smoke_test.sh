#!/usr/bin/env bash
# Smoke test for wikidata (generated 2026-12-14 by pi_todo maintenance).
set -u
cd "$1" 2>/dev/null || cd "$PWD" 2>/dev/null || true
cd "$(dirname "$0")/.."
fails=0
python3 - <<'PY'
import py_compile, sys, os
bad=0
try:
    py_compile.compile('conftest.py', doraise=True, cfile="/tmp/pc_smoke.pyc")
except Exception as e:
    print("PY-FAIL", e); bad+=1
try:
    py_compile.compile('tests/test_db_write.py', doraise=True, cfile="/tmp/pc_smoke.pyc")
except Exception as e:
    print("PY-FAIL", e); bad+=1
try:
    py_compile.compile('scripts/migrate_to_integer_ids.py', doraise=True, cfile="/tmp/pc_smoke.pyc")
except Exception as e:
    print("PY-FAIL", e); bad+=1
sys.exit(1 if bad else 0)
PY
[ $? -eq 0 ] || fails=$((fails+1))
php -l public/api.php >/dev/null 2>&1 || {{ echo PHP-FAIL public/api.php; fails=$((fails+1)); }}
python3 -c "import json;json.load(open('tests/benchmarks/lookup_benchmark.json'))" || {{ echo JSON-FAIL tests/benchmarks/lookup_benchmark.json; fails=$((fails+1)); }}
[ -f readme.md ] || {{ echo NO-README; }}
echo SMOKE-DONE
echo "RESULT: fails=$fails"
