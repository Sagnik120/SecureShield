# 05_lb_armor_optional.sh  -  STRETCH (~15 min + a few min to go live): one public IP for the app,
#   "/" -> web, "/api/*" -> api, and Cloud Armor (WAF + rate limit) in front of the api.
# Cloud Run already load-balances between its own instances; this adds ONE entry point,
# path routing and edge security. Cloud Armor only works attached to a load balancer.
# Console twin: Network services > Load balancing > Create > Application LB (public, global)
#               Network Security > Cloud Armor policies > Create policy
set -euo pipefail
source "$(dirname "$0")/00_config.sh"
gcloud services enable compute.googleapis.com

# 1) Static public IP
gcloud compute addresses create shop-ip --global --ip-version=IPV4
IP=$(gcloud compute addresses describe shop-ip --global --format="value(address)")

# 2) Serverless NEGs: "this backend is a Cloud Run service" (one per service) + backend services
for SVC in web api; do
  gcloud compute network-endpoint-groups create "${SVC}-neg" --region="$REGION" \
    --network-endpoint-type=serverless --cloud-run-service="$SVC"
  gcloud compute backend-services create "${SVC}-be" --global \
    --load-balancing-scheme=EXTERNAL_MANAGED --enable-logging --logging-sample-rate=1.0
  gcloud compute backend-services add-backend "${SVC}-be" --global \
    --network-endpoint-group="${SVC}-neg" --network-endpoint-group-region="$REGION"
done

# 3) URL map = routing rules: default -> web, /api/* -> api
gcloud compute url-maps create shop-lb --default-service=web-be
gcloud compute url-maps add-path-matcher shop-lb --path-matcher-name=paths \
  --default-service=web-be --path-rules="/api/*=api-be" --new-hosts="*"

# 4) Front door: HTTP proxy + forwarding rule on port 80
gcloud compute target-http-proxies create shop-proxy --url-map=shop-lb
gcloud compute forwarding-rules create shop-rule --global \
  --load-balancing-scheme=EXTERNAL_MANAGED --address=shop-ip \
  --target-http-proxy=shop-proxy --ports=80

# 5) Cloud Armor on the api backend: SQL injection, XSS, 60 requests/min per IP
gcloud compute security-policies create shop-armor --description="WAF + rate limit for api"
gcloud compute security-policies rules create 1000 --security-policy=shop-armor \
  --expression="evaluatePreconfiguredWaf('sqli-v33-stable', {'sensitivity': 1})" --action=deny-403
gcloud compute security-policies rules create 1001 --security-policy=shop-armor \
  --expression="evaluatePreconfiguredWaf('xss-v33-stable', {'sensitivity': 1})" --action=deny-403
gcloud compute security-policies rules create 2000 --security-policy=shop-armor \
  --src-ip-ranges="*" --action=throttle \
  --rate-limit-threshold-count=60 --rate-limit-threshold-interval-sec=60 \
  --conform-action=allow --exceed-action=deny-429 --enforce-on-key=IP
gcloud compute backend-services update api-be --global --security-policy=shop-armor

# 6) Frontend now calls the API on the same IP (same origin = no CORS needed)
gcloud run services update web --region="$REGION" --update-env-vars="API_URL=http://${IP}"
WEB_URL=$(gcloud run services describe web --region="$REGION" --format="value(status.url)")
# "^@^" tells gcloud to split on @ instead of commas, because the value itself contains a comma
gcloud run services update api --region="$REGION" --update-env-vars="^@^CORS_ORIGINS=http://${IP},${WEB_URL}"

echo "Load balancer IP: http://${IP}   (can take a few minutes, sometimes longer, to start serving)"
echo "Test:  curl -s http://${IP}/api/health ;  curl -s \"http://${IP}/api/health?id=1'%20OR%201=1--\"  (expect 403)"
# Optional lock-down (only after the LB works): block direct *.run.app access
# gcloud run services update api --region="$REGION" --ingress=internal-and-cloud-load-balancing
# gcloud run services update web --region="$REGION" --ingress=internal-and-cloud-load-balancing
