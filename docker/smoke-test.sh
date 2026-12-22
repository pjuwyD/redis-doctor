#!/usr/bin/env bash
# Check a built image against a real Redis.
# Usage: docker/smoke-test.sh cli|gui IMAGE VERSION [PLATFORM]
set -euo pipefail

kind=$1 image=$2 version=$3 platform=${4:-}
name="redis-doctor-smoke-$$"
run=(docker run --network "$name")
[ -z "$platform" ] || run+=(--platform "$platform")

cleanup() {
  docker rm -fv "$name-redis" "$name-gui" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker network create "$name" >/dev/null
docker run -d --name "$name-redis" --network "$name" --network-alias redis redis:7-alpine >/dev/null
until docker exec "$name-redis" redis-cli ping >/dev/null 2>&1; do sleep 0.5; done

got=$("${run[@]}" --rm "$image" version)
[ "$got" = "$version" ] || { echo "version is $got, expected $version"; exit 1; }

"${run[@]}" --rm "$image" analyze redis://redis:6379 --format json |
  python3 -c 'import json, sys; r = json.load(sys.stdin); assert r["server"]["redis_version"].startswith("7."); assert not r["skipped"], r["skipped"]'

if [ "$kind" = gui ]; then
  "${run[@]}" -d --name "$name-gui" "$image" >/dev/null
  # Runs in the container: analyze, read the stored report, export it as PDF.
  docker exec -i "$name-gui" python - <<'PY'
import json, time, urllib.request

def call(path, body=None):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request("http://localhost:8787" + path, data, {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=60).read()

for _ in range(60):
    try:
        call("/")
        break
    except OSError:
        time.sleep(1)
report = json.loads(call("/api/analyze", {"target": "redis://redis:6379"}))
assert json.loads(call("/api/reports")), "the report was not stored"
assert call(f"/api/export/{report['id']}.pdf").startswith(b"%PDF")
PY
fi
echo "ok: $kind $version ${platform:-native}"
