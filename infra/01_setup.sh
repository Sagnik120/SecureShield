# 01_setup.sh  -  ONE TIME: project, billing, APIs, image registry, service accounts, budget
# Console twin: project picker > New project | APIs & Services > Library | Artifact Registry >
#               Create repository | IAM & Admin > Service accounts | Billing > Budgets & alerts
set -euo pipefail
source "$(dirname "$0")/00_config.sh"

# retry CMD...: a brand-new project / API can answer PERMISSION_DENIED for 1-3 minutes
# while Google spreads your Owner rights. We wait and try again (up to ~4 minutes).
retry() {
  local i
  for i in 1 2 3 4 5 6 7 8; do
    "$@" && return 0
    echo "  ...not ready yet (normal for a new project). Waiting 30 s, then retry $i/8"
    sleep 30
  done
  echo "Still failing after 4 minutes: see the guide, troubleshooting row 'PERMISSION_DENIED after project creation'"
  return 1
}

# 1) Project (reuse if it exists) and link the course billing account
if gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1; then
  echo "Using existing project $PROJECT_ID"
else
  echo "Creating project $PROJECT_ID ..."
  gcloud projects create "$PROJECT_ID" --name="Shop AI hackathon" || {
    echo "Could not create the project (ID taken, no permission, or project quota reached)."
    echo "Fix: bash infra/00_init_env.sh  -> choose another ID, or an existing project from 00_preflight.sh"
    exit 1; }
fi
gcloud config set project "$PROJECT_ID" --quiet >/dev/null 2>&1
gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT" || {
  echo "Could not link billing. Check the ID with 00_preflight.sh (section 2, OPEN = True)."
  exit 1; }

# 1b) Am I Owner of this project? (the creator normally is)
ME=$(gcloud config get-value account 2>/dev/null)
ROLES=$(gcloud projects get-iam-policy "$PROJECT_ID" --flatten="bindings[].members" \
  --filter="bindings.members:user:${ME}" --format="value(bindings.role)" 2>/dev/null | tr '\n' ' ')
echo "Your roles on $PROJECT_ID: ${ROLES:-none visible}"
case "$ROLES" in *roles/owner*) ;; *) echo "WARNING: you are not Owner here; later steps may fail (see guide 2.2)";; esac

# 2) Switch on only the APIs we use
retry gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com iam.googleapis.com \
  logging.googleapis.com monitoring.googleapis.com billingbudgets.googleapis.com

# 3) Private Docker image registry in our region
if gcloud artifacts repositories describe "$AR_REPO" --location="$REGION" >/dev/null 2>&1; then
  echo "Artifact Registry repository $AR_REPO already exists"
else
  retry gcloud artifacts repositories create "$AR_REPO" --repository-format=docker \
    --location="$REGION" --description="Images for web, api, agent"
fi

# 4) One identity per service (least privilege) + one for CI deployments
for SA in web-sa api-sa agent-sa deployer-sa; do
  gcloud iam service-accounts describe "${SA}@${PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1 || \
    retry gcloud iam service-accounts create "$SA" --display-name="$SA"
done
sleep 15   # new service accounts take a few seconds to become usable in IAM

# 5) What the CI deployer may do: push images, deploy Cloud Run, write build logs
for ROLE in roles/run.developer roles/artifactregistry.writer roles/logging.logWriter; do
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${DEPLOY_SA}" --role="$ROLE" --condition=None >/dev/null
done
# ... and it may deploy services that run AS web-sa / api-sa / agent-sa ("act as")
for RUNTIME in "$WEB_SA" "$API_SA" "$AGENT_SA"; do
  retry gcloud iam service-accounts add-iam-policy-binding "$RUNTIME" \
    --member="serviceAccount:${DEPLOY_SA}" --role="roles/iam.serviceAccountUser" >/dev/null
done

# 6) Budget alert at 50% / 90% / 100% of 10 USD (needs billing permissions; else do it in Console)
gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
  --display-name="hackathon-budget" --budget-amount=10USD \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0 \
  || echo "Budget not created here: Console > Billing > Budgets & alerts > Create budget"

echo "Setup done. Next: bash infra/02_secrets.sh"
