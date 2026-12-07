# 99_cleanup.sh  -  after the hackathon: delete everything that can cost money (front to back)
source "$(dirname "$0")/00_config.sh"
Q="--quiet"
# Load balancer + Cloud Armor (only if you ran 05)
gcloud compute forwarding-rules delete shop-rule --global $Q 2>/dev/null
gcloud compute target-http-proxies delete shop-proxy --global $Q 2>/dev/null
gcloud compute url-maps delete shop-lb --global $Q 2>/dev/null
gcloud compute backend-services delete web-be api-be --global $Q 2>/dev/null
gcloud compute security-policies delete shop-armor $Q 2>/dev/null
gcloud compute network-endpoint-groups delete web-neg api-neg --region="$REGION" $Q 2>/dev/null
gcloud compute addresses delete shop-ip --global $Q 2>/dev/null
# CI/CD triggers, services, images, secrets
for SVC in web api agent; do
  gcloud builds triggers delete "deploy-${SVC}" --region="$CONN_REGION" $Q 2>/dev/null
  gcloud run services delete "$SVC" --region="$REGION" $Q 2>/dev/null
done
gcloud artifacts repositories delete "$AR_REPO" --location="$REGION" $Q
gcloud secrets delete database-url $Q; gcloud secrets delete gemini-api-key $Q; gcloud secrets delete jwt-secret $Q
# Simplest alternative: delete the whole project (recoverable for ~30 days)
# gcloud projects delete "$PROJECT_ID"
