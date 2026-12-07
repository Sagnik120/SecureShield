# 03_first_deploy.sh  -  ONE TIME: create the 3 Cloud Run services with all their settings.
# They start with Google's tiny "hello" image; CI (04) later replaces only the image.
# --min=1 (service level) keeps ONE warm instance per service for the live version: no cold
# starts in the demo. (Per-revision --min-instances would also keep every tagged revision warm.)
# Console twin: Cloud Run > Deploy container > (Container, Variables & Secrets, Security, Scaling)
set -euo pipefail
source "$(dirname "$0")/00_config.sh"
HELLO="us-docker.pkg.dev/cloudrun/container/hello"

# Public access check. University organisations may block "allUsers" (anyone on the internet).
# Then gcloud deploys the service but can't make it public. We detect that and switch the
# service to --no-invoker-iam-check (public without an allUsers grant).
ensure_public() {
  [ "$INVOKER_FLAG" = "--allow-unauthenticated" ] || return 0
  if gcloud run services get-iam-policy "$1" --region="$REGION" --format=json 2>/dev/null | grep -q allUsers; then
    echo "public: $1 (allUsers)"
  else
    echo "allUsers is blocked by your organisation: switching $1 to --no-invoker-iam-check"
    gcloud run services update "$1" --region="$REGION" --no-invoker-iam-check >/dev/null \
      && echo "public: $1 (invoker IAM check disabled)" \
      || echo "WARNING: $1 is not public. See the guide, section 2.2 (public access blocked)."
  fi
}

AGENT_URL=""
if [ -n "$AGENT_DIR" ]; then
# agent: PRIVATE (no public access). Slow, memory-hungry LLM calls -> low concurrency, long timeout
gcloud run deploy agent --image="$HELLO" --region="$REGION" \
  --service-account="$AGENT_SA" --no-allow-unauthenticated \
  --set-secrets="DATABASE_URL=database-url:latest,GEMINI_API_KEY=gemini-api-key:latest,JWT_SECRET=jwt-secret:latest" \
  --set-env-vars="GEMINI_MODEL=${GEMINI_MODEL},ENVIRONMENT=production,RAG_MEDIUM_THRESHOLD=0.55" \
  --cpu=1 --memory=1Gi --concurrency=10 --timeout=300 \
  --min=1 --max-instances=5 \
  --add-custom-audiences=shop-agent   # lets CI test candidate revisions (tag URLs) with a token
AGENT_URL=$(gcloud run services describe agent --region="$REGION" --format="value(status.url)")

# Only api-sa may call the agent (Cloud Run Invoker role on that one service)
gcloud run services add-iam-policy-binding agent --region="$REGION" \
  --member="serviceAccount:${API_SA}" --role=roles/run.invoker
# ... and the CI deployer, only to smoke-test new revisions before they get traffic
gcloud run services add-iam-policy-binding agent --region="$REGION" \
  --member="serviceAccount:${DEPLOY_SA}" --role=roles/run.invoker
fi

# api: PUBLIC. Fast CRUD -> high concurrency
gcloud run deploy api --image="$HELLO" --region="$REGION" \
  --service-account="$API_SA" $INVOKER_FLAG \
  --set-secrets="DATABASE_URL=database-url:latest,JWT_SECRET=jwt-secret:latest" \
  --set-env-vars="AGENT_URL=${AGENT_URL:-none}" \
  --cpu=1 --memory=512Mi --concurrency=80 --timeout=120 \
  --min=1 --max-instances=10 --cpu-boost \
  || echo "(deploy reported a problem: checking the service and public access next)"
gcloud run services describe api --region="$REGION" >/dev/null   # stops here if api really failed
ensure_public api
API_URL=$(gcloud run services describe api --region="$REGION" --format="value(status.url)")

# web: PUBLIC. nginx serving the React build; API_URL is read at container start (config.js)
gcloud run deploy web --image="$HELLO" --region="$REGION" \
  --service-account="$WEB_SA" $INVOKER_FLAG \
  --set-env-vars="API_URL=${API_URL}" \
  --cpu=1 --memory=256Mi --concurrency=200 \
  --min=1 --max-instances=5 \
  || echo "(deploy reported a problem: checking the service and public access next)"
gcloud run services describe web --region="$REGION" >/dev/null
ensure_public web
WEB_URL=$(gcloud run services describe web --region="$REGION" --format="value(status.url)")

# api must accept browser calls from the web origin (CORS)
gcloud run services update api --region="$REGION" --update-env-vars="CORS_ORIGINS=${WEB_URL}"

echo "web:   $WEB_URL"; echo "api:   $API_URL"; echo "agent: ${AGENT_URL:-not used} (private)"
# No agent service: AI code runs inside api, so api gets the Gemini key instead
if [ -z "$AGENT_DIR" ]; then
  gcloud secrets add-iam-policy-binding gemini-api-key --member="serviceAccount:${API_SA}" \
    --role=roles/secretmanager.secretAccessor >/dev/null
  gcloud run services update api --region="$REGION" \
    --update-secrets="GEMINI_API_KEY=gemini-api-key:latest" --update-env-vars="GEMINI_MODEL=${GEMINI_MODEL}"
fi
echo "Next: connect GitHub (Console) and run: bash infra/04_github_cicd.sh"
