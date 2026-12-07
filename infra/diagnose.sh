# diagnose.sh  -  "a deploy failed / something doesn't work": prints the likely reason. Read-only.
#   bash infra/diagnose.sh
source "$(dirname "$0")/00_config.sh" >/dev/null
line(){ printf '\n== %s ==\n' "$1"; }

line "1. Secrets (values are NOT printed, only checked)"
U=$(gcloud secrets versions access latest --secret=database-url 2>/dev/null)
if [ -z "$U" ]; then echo "  database-url: MISSING or not readable"
else
  case "$U" in postgresql://*|postgres://*) echo "  ok   database-url starts with postgresql://";;
    *) echo "  FAIL database-url does not START with postgresql:// (did you paste a psql command or quotes?)";; esac
  echo "$U" | grep -q -- "-pooler" && echo "  ok   pooled host (-pooler)" || echo "  WARN not the pooled URL (no -pooler in host)"
  echo "$U" | grep -q "sslmode=require" && echo "  ok   sslmode=require" || echo "  WARN sslmode=require missing"
  echo "$U" | grep -q "[[:space:]'\"]" && echo "  FAIL contains spaces or quotes" || echo "  ok   no spaces or quotes"
  echo "       host: $(echo "$U" | sed -E 's#^[^@]*@([^/?]*).*#\1#')"
fi
K=$(gcloud secrets versions access latest --secret=gemini-api-key 2>/dev/null)
if [ -z "$K" ]; then echo "  gemini-api-key: MISSING"
else
  CODE=$(curl -s -o /dev/null -w "%{http_code}" -H "x-goog-api-key: $K" \
    "https://generativelanguage.googleapis.com/v1beta/models" || echo "000")
  if [ "$CODE" = "200" ]; then echo "  ok   gemini-api-key works (Gemini API answered 200)"
  else echo "  FAIL gemini-api-key: Gemini API answered HTTP $CODE (400/401/403 = wrong or restricted key)"; fi
fi
echo "  Fix a secret: bash infra/02_secrets.sh  (or for the DB only: bash infra/07_new_repo.sh db)"

for SVC in $(active_services); do
  line "2. $SVC"
  gcloud run services describe "$SVC" --region="$REGION" \
    --format="value(status.latestCreatedRevisionName, status.latestReadyRevisionName)" 2>/dev/null \
    | awk '{ if ($1==$2) print "  newest revision is healthy: " $1; else print "  newest revision " $1 " FAILED; still serving " $2 }'
  echo "  last errors (newest first):"
  gcloud logging read "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"$SVC\" AND severity>=ERROR" \
    --limit=15 --freshness=3h --format="value(timestamp.date('%H:%M:%S'), textPayload)" 2>/dev/null \
    | sed 's/^/    /' | cut -c1-180
done

if [ -n "$AGENT_DIR" ]; then
  line "2b. agent access (private service)"
  echo "  invoker members (need api-sa and deployer-sa):"
  gcloud run services get-iam-policy agent --region="$REGION" \
    --flatten="bindings[].members" --filter="bindings.role:roles/run.invoker" \
    --format="value(bindings.members)" 2>/dev/null | sed 's/^/    /'
  echo "  custom audiences (need shop-agent): $(gcloud run services describe agent --region="$REGION" \
    --format="value(metadata.annotations['run.googleapis.com/custom-audiences'])" 2>/dev/null)"
  echo "  fix both:  bash infra/fix_agent_access.sh"
fi

line "3. Latest build of each service (Cloud Build, region $CONN_REGION)"
for SVC in $(active_services); do
  read -r ID STATUS <<<"$(gcloud builds list --region="$CONN_REGION" --limit=1 \
    --filter="substitutions._SERVICE=$SVC" --format="value(id, status)" 2>/dev/null)"
  [ -z "${ID:-}" ] && { echo "  $SVC: no builds yet"; continue; }
  echo "  $SVC: $STATUS  (build $ID)"
  if [ "$STATUS" = "FAILURE" ]; then
    echo "    failed step + last lines of its log:"
    gcloud builds describe "$ID" --region="$CONN_REGION" \
      --format="value(steps[].id, steps[].status)" 2>/dev/null | sed 's/^/      steps: /'
    gcloud builds log "$ID" --region="$CONN_REGION" 2>/dev/null | grep -v "^$" | tail -18 | sed 's/^/      /' | cut -c1-170
  fi
done
echo
echo "Full log of a build: Console > Cloud Build > History (region $CONN_REGION) > click it > red step"
