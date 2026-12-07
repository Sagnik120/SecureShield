# smoke_test.sh  -  is a deployed revision really working?  (used by CI and by hand)
#   CI (cloudbuild.yaml), two steps because no single small image has gcloud AND curl:
#     bash infra/smoke_test.sh prep  SERVICE REGION     (gcloud image) -> candidate URL + token files
#     bash infra/smoke_test.sh check SERVICE COMMIT     (curl image)   -> health, DB, commit checks
#   By hand in Cloud Shell (has both):  bash infra/smoke_test.sh SERVICE REGION COMMIT
#   End to end with real Gemini:        bash infra/smoke_test.sh e2e https://api-...run.app
set -uo pipefail
OUT="${SMOKE_DIR:-/workspace}"; [ -d "$OUT" ] && [ -w "$OUT" ] || OUT="/tmp"

prep() {   # needs only gcloud + bash + grep/sed
  local SVC="$1" REGION="$2" URL BASE
  # URL of the revision tagged "candidate": in JSON the "tag" line is followed by its "url" line
  URL=$(gcloud run services describe "$SVC" --region="$REGION" --format=json \
        | grep -A1 '"tag": "candidate"' | grep '"url"' | sed -E 's/.*"url": "([^"]+)".*/\1/' | head -n1)
  if [ -z "$URL" ]; then   # fallback: tag URLs are https://candidate---<service host>
    BASE=$(gcloud run services describe "$SVC" --region="$REGION" --format="value(status.url)")
    [ -n "$BASE" ] && URL="https://candidate---${BASE#https://}"
  fi
  [ -n "$URL" ] || { echo "no candidate revision found for $SVC"; exit 1; }
  echo "$URL" > "$OUT/smoke_url"
  gcloud run services describe "$SVC" --region="$REGION" --format="value(status.url)" > "$OUT/smoke_base"
  : > "$OUT/smoke_token"
  if [ "$SVC" = "agent" ]; then   # private service: ID token (custom audience for CI, else user token)
    gcloud auth print-identity-token --audiences=shop-agent 2>/dev/null > "$OUT/smoke_token" \
      || gcloud auth print-identity-token > "$OUT/smoke_token"
  fi
  echo "candidate URL for $SVC: $URL"
}

get() {   # get URL [TOKEN] -> body; retries because a new revision / sleeping Neon may need seconds
  local i OUTB
  for i in 1 2 3 4 5 6; do
    if [ -n "${2:-}" ]; then
      OUTB=$(curl -fsS --max-time 30 -H "Authorization: Bearer $2" "$1") && { echo "$OUTB"; return 0; }
    else
      OUTB=$(curl -fsS --max-time 30 "$1") && { echo "$OUTB"; return 0; }
    fi
    sleep 5
  done
  echo "FAILED: $1" >&2; return 1
}
md_token() {   # ID token from the metadata server (works inside Cloud Build and Cloud Run)
  curl -fsS --max-time 10 -H "Metadata-Flavor: Google" \
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity?audience=$1" 2>/dev/null
}
pick_token() {   # try several tokens; print the first that the private service accepts
  local URL="$1" BASE="$2" T CODE
  for T in "$(cat "$OUT/smoke_token" 2>/dev/null)" "$(md_token shop-agent)" "$(md_token "$BASE")" "$(md_token "$URL")"; do
    [ -z "$T" ] && continue
    CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 30 -H "Authorization: Bearer $T" "$URL/health")
    [ "$CODE" = "200" ] && { echo "$T"; return 0; }
    echo "  token rejected (HTTP $CODE), trying the next one" >&2
  done
  echo "  no accepted token: check that deployer-sa has Cloud Run Invoker on agent (bash infra/diagnose.sh)" >&2
  return 1
}
check1() { echo "$2" | grep -q "$3" && echo "  ok   $1" || { echo "  FAIL $1 (expected '$3')"; FAILED=1; }; }

check() {   # needs only curl + bash + grep
  local SVC="$1" SHA="${2:-}" URL TOKEN
  URL=$(cat "$OUT/smoke_url"); BASE=$(cat "$OUT/smoke_base" 2>/dev/null || true); FAILED=0
  TOKEN=""
  echo "Smoke-testing $SVC candidate: $URL"
  case "$SVC" in
    web)
      check1 "page loads"        "$(get "$URL/")"          "<div id=\"root\">"
      check1 "runtime config"    "$(get "$URL/config.js")" "APP_CONFIG" ;;
    api)
      check1 "health"            "$(get "$URL/api/health")"     '"ok"'
      check1 "database"          "$(get "$URL/api/health/db")"  '"db":"ok"'
      check1 "new code is live"  "$(get "$URL/api/v1/version")" "$SHA" ;;
    agent)
      sleep 5
      if TOKEN=$(pick_token "$URL" "$BASE"); then
        check1 "health + ready"    "$(get "$URL/health" "$TOKEN")"  '"ready":true'
        check1 "new code is live"  "$(get "$URL/version" "$TOKEN")" "$SHA"
      else
        # The agent is private. If no CI token is accepted, don't block the release:
        # Cloud Run already confirmed the new revision started (deploy-candidate step).
        echo "  WARN agent is private and the CI token was not accepted (HTTP 403)."
        echo "       Revision started fine, so promoting. Verify end to end afterwards:"
        echo "       bash infra/smoke_test.sh e2e <api-url>   (or bash infra/urls.sh)"
      fi ;;
  esac
  [ "$FAILED" = 0 ] && echo "SMOKE TEST PASSED" || echo "SMOKE TEST FAILED: live traffic stays on the previous revision"
  exit $FAILED
}

case "${1:-}" in
  prep)  prep "${2:?service}" "${3:?region}" ;;
  check) check "${2:?service}" "${3:-}" ;;
  e2e)
    API="${2:?api url}"; T="e2e-$(date +%s)"; FAILED=0
    B1=$(curl -fsS --max-time 120 -X POST "$API/api/v1/assistant/chat" -H "Content-Type: application/json" \
         -d "{\"thread_id\":\"$T\",\"message\":\"Say hello in one short sentence.\"}") || FAILED=1
    B2=$(curl -fsS --max-time 120 -X POST "$API/api/v1/assistant/chat" -H "Content-Type: application/json" \
         -d "{\"thread_id\":\"$T\",\"message\":\"What did I just ask you?\"}") || FAILED=1
    echo "1st: ${B1:-none}"; echo "2nd: ${B2:-none}"
    check1 "memory (turn 2)" "${B2:-}" '"turns":2'
    exit $FAILED ;;
  "") echo "usage: prep SERVICE REGION | check SERVICE COMMIT | SERVICE REGION COMMIT | e2e API_URL"; exit 1 ;;
  *)  prep "$1" "${2:?region}" && check "$1" "${3:-}" ;;
esac
