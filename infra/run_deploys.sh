# run_deploys.sh  -  start the CI/CD pipeline for every service now (same as a push to main)
#   bash infra/run_deploys.sh            all services
#   bash infra/run_deploys.sh api        only one service
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
SERVICES="${1:-$(active_services | xargs)}"
for SVC in $SERVICES; do
  gcloud builds triggers run "deploy-${SVC}" --region="$CONN_REGION" --branch=main \
    --format="value(metadata.build.id)" >/dev/null && echo "started: deploy-${SVC}"
done
echo "Watch: Console > Cloud Build > History, region dropdown = $CONN_REGION  (first builds: 4-8 min)"
