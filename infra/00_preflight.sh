# 00_preflight.sh  -  READ-ONLY checks for a student / education account. Changes nothing.
# Run:  bash infra/00_preflight.sh            (optionally: bash infra/00_preflight.sh <project-id>)
line(){ printf '\n== %s ==\n' "$1"; }

line "1. Who am I"
gcloud auth list --filter=status:ACTIVE --format="value(account)"
echo "(A college e-mail usually means your projects sit inside the university's organisation.)"

line "2. Billing accounts I can use  ->  copy the ACCOUNT_ID with OPEN = True"
gcloud billing accounts list --format="table(name.basename():label=ACCOUNT_ID, displayName:label=NAME, open)"
echo "Remaining credit and expiry date: Console -> Billing -> Credits."

line "3. My projects and the billing account each one uses"
for P in $(gcloud projects list --format="value(projectId)"); do
  B=$(gcloud billing projects describe "$P" --format="value(billingAccountName.basename())" 2>/dev/null)
  printf '  %-32s billing: %s\n' "$P" "${B:-none / not visible}"
done

P="${1:-}"
if [ -z "$P" ] && [ -f "$HOME/shop-ai.env" ]; then source "$HOME/shop-ai.env"; P="$PROJECT_ID"; fi
line "4. Chosen project"
if [ -z "$P" ]; then
  echo "None chosen yet: fine. You choose it in the next step (bash infra/00_init_env.sh)."
elif gcloud projects describe "$P" >/dev/null 2>&1; then
  echo "$P exists and you can access it."
  gcloud projects describe "$P" --format="value(parent.type, parent.id)"
else
  echo "$P does not exist yet (01_setup.sh will create it) or you can't access it."
fi
D=$(gcloud config get-value project 2>/dev/null)
if [ -n "$D" ] && ! gcloud projects describe "$D" >/dev/null 2>&1; then
  echo "Note: Cloud Shell's default project ($D) is not accessible to you. Harmless: our scripts set their own."
fi

line "5. Organisation policies (students usually can't read them)"
if [ -n "$P" ] && gcloud projects describe "$P" >/dev/null 2>&1; then
  for C in iam.allowedPolicyMemberDomains gcp.resourceLocations run.allowedIngress; do
    printf -- '--- %s: ' "$C"
    gcloud org-policies describe "$C" --project="$P" --effective --format="value(spec.rules)" 2>/dev/null \
      || echo "not visible"
  done
fi
echo "\"not visible\" is normal. The one that matters (public access to web/api) is tested"
echo "automatically by 03_first_deploy.sh, which switches to a fallback if it is blocked."

line "6. Can I create projects?"
echo "You probably can if you created projects before (see section 3). If 01_setup.sh says"
echo "\"permission denied\" or \"quota exceeded\", choose an existing project of yours instead."
