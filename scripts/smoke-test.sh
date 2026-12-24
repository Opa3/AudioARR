#!/usr/bin/env bash
# Start the image once and check that it behaves like a deployable AudioARR container.
#
#   scripts/smoke-test.sh <image> [container-name]
#
# Safe on a shared Docker host: publishes no host ports and removes exactly the one container
# (and its anonymous volume) that it created, also when a check fails.
set -euo pipefail

image="${1:?usage: smoke-test.sh <image> [container-name]}"
name="${2:-audioarr-smoke-$$}"
puid=4242
pgid=4343

cleanup() {
    docker rm --force --volumes "${name}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {
    echo "FAILED: $*" >&2
    echo "--- container log ---" >&2
    docker logs "${name}" >&2 || true
    exit 1
}

# With the same few rights as in docker/compose.example.yaml.
docker run --detach --name "${name}" --env "PUID=${puid}" --env "PGID=${pgid}" \
    --security-opt no-new-privileges:true --cap-drop ALL \
    --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add SETGID --cap-add SETUID \
    --read-only --tmpfs /tmp --pids-limit 512 "${image}" >/dev/null

echo "Waiting for the container to become healthy ..."
status="starting"
for _ in $(seq 1 60); do
    status="$(docker inspect --format '{{.State.Health.Status}}' "${name}")"
    [ "${status}" = "healthy" ] && break
    [ "$(docker inspect --format '{{.State.Running}}' "${name}")" = "true" ] || fail "container exited"
    sleep 2
done
[ "${status}" = "healthy" ] || fail "container did not become healthy (status: ${status})"

ids="$(docker exec "${name}" awk '/^Uid:/ {uid=$2} /^Gid:/ {gid=$2} END {print uid ":" gid}' /proc/1/status)"
[ "${ids}" = "${puid}:${pgid}" ] || fail "application runs as ${ids}, expected ${puid}:${pgid}"
echo "Application runs as ${ids} (not root)"

docker exec --interactive "${name}" python - <<'PY' || fail "API or web UI check failed"
import json
import shutil
import urllib.error
import urllib.request

base = "http://127.0.0.1:8585"

assert shutil.which("ffmpeg"), "ffmpeg is missing in the image"
assert shutil.which("ffprobe"), "ffprobe is missing in the image"
print("ffmpeg and ffprobe are installed")

try:
    urllib.request.urlopen(f"{base}/api/v1/system/status", timeout=5)
except urllib.error.HTTPError as exc:
    assert exc.code == 401, f"API without login answered {exc.code}, expected 401"
else:
    raise AssertionError("API answers without login")
print("API refuses requests without login")

auth = json.load(urllib.request.urlopen(f"{base}/api/v1/auth/status", timeout=5))
assert auth["setup_required"] and not auth["authenticated"], auth
print("Login status:", auth)

page = urllib.request.urlopen(f"{base}/login", timeout=5)
assert page.status == 200 and "text/html" in page.headers["content-type"], "web UI is not served"
print("Web UI is served")
PY

# No `grep -q` here: it quits at the first match, `docker logs` then dies of SIGPIPE, and
# `pipefail` turns that into a failure whenever the log is long enough (seen on GitHub's runners).
docker logs "${name}" 2>&1 | grep -E "setup code: [A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}" >/dev/null \
    || fail "the setup code for the first login is not in the log"
echo "Setup code is in the log"

# Restart from the web UI (AP-232): the process replaces itself, the container keeps running.
code="$(docker logs "${name}" 2>&1 | grep -Eo 'setup code: [A-Z0-9-]+' | tail -n 1 | cut -d' ' -f3)"
docker exec --interactive --env "SETUP_CODE=${code}" "${name}" python - <<'PY' \
    || fail "restart from the web UI failed"
import http.cookiejar
import json
import os
import time
import urllib.request

base = "http://127.0.0.1:8585"
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def post(path, body=None, headers=None):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode() if body is not None else b"",
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    return opener.open(request, timeout=10)


post(
    "/api/v1/auth/setup",
    {"setup_code": os.environ["SETUP_CODE"], "username": "smoke", "password": "smoke-test-1234"},
)
csrf = next(cookie.value for cookie in jar if cookie.name == "audioarr_csrf")
status = json.load(opener.open(base + "/api/v1/system/status", timeout=5))
assert status["can_restart"], status
assert post("/api/v1/system/restart", headers={"X-CSRF-Token": csrf}).status == 202

time.sleep(3)
deadline = time.time() + 90
while True:
    try:
        urllib.request.urlopen(base + "/healthz", timeout=2)
        break
    except OSError:
        if time.time() > deadline:
            raise AssertionError("AudioARR is not back after the restart") from None
        time.sleep(0.5)
status = json.load(opener.open(base + "/api/v1/system/status", timeout=5))
print("Back after the restart, logged in still, up for", status["uptime_seconds"], "s")
PY
starts="$(docker logs "${name}" 2>&1 | grep -c 'Starting AudioARR' || true)"
[ "${starts}" = "2" ] || fail "expected two starts in the log after the restart, found ${starts}"
[ "$(docker inspect --format '{{.State.Running}}' "${name}")" = "true" ] || fail "container exited"
ids="$(docker exec "${name}" awk '/^Uid:/ {uid=$2} /^Gid:/ {gid=$2} END {print uid ":" gid}' /proc/1/status)"
[ "${ids}" = "${puid}:${pgid}" ] || fail "after the restart the application runs as ${ids}"
echo "Restart from the web UI works, still as ${ids}"

docker stop --time 15 "${name}" >/dev/null
exit_code="$(docker inspect --format '{{.State.ExitCode}}' "${name}")"
[ "${exit_code}" = "0" ] || fail "container did not shut down cleanly (exit code ${exit_code})"
echo "Clean shutdown"
echo "Smoke test passed"
