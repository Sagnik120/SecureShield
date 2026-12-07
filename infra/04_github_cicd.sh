# 04_github_cicd.sh  -  ONE TIME: push to main => only the changed service rebuilds and redeploys
# STEP A (browser, ~5 min) - connect GitHub to Cloud Build (2nd gen):
#   Console > Cloud Build > Repositories > 2nd gen tab > Create host connection
#   Region = asia-southeast1 (another region also works: this script finds it), Name = github-conn
#   > Connect > authorise + install the "Google Cloud Build" GitHub App > Link repository.
# STEP B (this script) - find the connection, link the repo, one trigger per folder.
# Triggers live in the connection's region; builds still deploy to Cloud Run in $REGION.
set -euo pipefail
source "$(dirname "$0")/00_config.sh"
[ -n "$GITHUB_REPO" ] && [ -n "$GITHUB_OWNER" ] || {
  echo "GITHUB_OWNER / GITHUB_REPO are empty: run  bash infra/00_init_env.sh  inside the repo folder"; exit 1; }

# 1) Find the GitHub connection (any name, in the usual regions)
FOUND_REGION=""; FOUND_CONN=""
for R in "$CONN_REGION" "$REGION" asia-south1 asia-south2 asia-southeast2 asia-east1 us-central1 europe-west1; do
  NAMES=$(gcloud builds connections list --region="$R" --format="value(name.basename())" 2>/dev/null || true)
  [ -z "$NAMES" ] && continue
  FOUND_REGION="$R"
  if echo "$NAMES" | grep -qx "$CONN"; then FOUND_CONN="$CONN"; else FOUND_CONN=$(echo "$NAMES" | head -n1); fi
  break
done
if [ -z "$FOUND_REGION" ]; then
  echo "No Cloud Build GitHub connection found. Do STEP A in the Console first (guide Part F, F1-F3)."
  exit 1
fi
CONN="$FOUND_CONN"; CONN_REGION="$FOUND_REGION"
echo "GitHub connection: $CONN in region $CONN_REGION"
[ "$CONN_REGION" != "$REGION" ] && echo "(Different from $REGION: fine. Use region $CONN_REGION on the Cloud Build pages.)"
# remember it for the other scripts
sed -i '/^export CONN=/d;/^export CONN_REGION=/d' "$HOME/shop-ai.env"
printf 'export CONN="%s"\nexport CONN_REGION="%s"\n' "$CONN" "$CONN_REGION" >> "$HOME/shop-ai.env"

# 2) The linked repository (Console names it <owner>-<repo>); link it if it isn't yet
REPO_RES=$(gcloud builds repositories list --connection="$CONN" --region="$CONN_REGION" \
  --format="value(name)" | grep -iE "(/|-)${GITHUB_REPO}$" | head -n1 || true)
if [ -z "$REPO_RES" ]; then
  gcloud builds repositories create "$GITHUB_REPO" --connection="$CONN" --region="$CONN_REGION" \
    --remote-uri="https://github.com/${GITHUB_OWNER}/${GITHUB_REPO}.git"
  REPO_RES="projects/${PROJECT_ID}/locations/${CONN_REGION}/connections/${CONN}/repositories/${GITHUB_REPO}"
fi
# gcloud may print only the short name (e.g. Owner-repo): build the full resource path
case "$REPO_RES" in
  projects/*) ;;
  *) REPO_RES="projects/${PROJECT_ID}/locations/${CONN_REGION}/connections/${CONN}/repositories/${REPO_RES}" ;;
esac
echo "Repository: $REPO_RES"

# 3) One trigger per service folder, all using infra/cloudbuild.yaml
for SVC in $(active_services); do
  DIR="$(dir_of "$SVC")"                        # Cloud Run service -> repo folder
  gcloud builds triggers describe "deploy-${SVC}" --region="$CONN_REGION" >/dev/null 2>&1 && continue
  gcloud builds triggers create github --name="deploy-${SVC}" --region="$CONN_REGION" \
    --repository="$REPO_RES" --branch-pattern='^main$' \
    --included-files="${DIR}/**" \
    --build-config="infra/cloudbuild.yaml" \
    --substitutions="_SERVICE=${SVC},_DIR=${DIR},_REGION=${REGION},_AR_REPO=${AR_REPO}" \
    --service-account="projects/${PROJECT_ID}/serviceAccounts/${DEPLOY_SA}"
done
gcloud builds triggers list --region="$CONN_REGION" --format="table(name, github.push.branch, includedFiles)"
echo
echo "Next: run all deploys once with:   bash infra/run_deploys.sh"
echo "Watch: Console > Cloud Build > History, region dropdown = $CONN_REGION"
