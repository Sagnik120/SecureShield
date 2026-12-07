# lb_down.sh  -  remove ONLY the load balancer + Cloud Armor (the parts with no free tier) and point the
# website back at the api's own run.app URL. Cloud Run services, images, secrets and CI/CD are untouched.
# Re-create any time (~15 min to go live):  bash infra/05_lb_armor_optional.sh
#   bash infra/lb_down.sh
set -uo pipefail
source "$(dirname "$0")/00_config.sh"
Q="--quiet"
API_URL=$(gcloud run services describe api --region="$REGION" --format="value(status.url)")
WEB_URL=$(gcloud run services describe web --region="$REGION" --format="value(status.url)")

echo "1/2 Website calls the api directly again"
gcloud run services update web --region="$REGION" --update-env-vars="API_URL=${API_URL}" >/dev/null
gcloud run services update api --region="$REGION" --update-env-vars="^@^CORS_ORIGINS=${WEB_URL}" >/dev/null
gcloud run services update web --region="$REGION" --ingress=all >/dev/null 2>&1
gcloud run services update api --region="$REGION" --ingress=all >/dev/null 2>&1

echo "2/2 Delete load balancer pieces (front to back)"
gcloud compute forwarding-rules delete shop-rule --global $Q
gcloud compute target-http-proxies delete shop-proxy --global $Q
gcloud compute url-maps delete shop-lb --global $Q
gcloud compute backend-services delete web-be api-be --global $Q
gcloud compute security-policies delete shop-armor $Q
gcloud compute network-endpoint-groups delete web-neg api-neg --region="$REGION" $Q
gcloud compute addresses delete shop-ip --global $Q
echo "Done. Open the app at: $WEB_URL"
