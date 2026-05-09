#!/usr/bin/env bash
# EGC Song Tracker — Google Cloud deployment
set -euo pipefail

PROJECT="${GCP_PROJECT:-egc-song-tracker}"
REGION="${GCP_REGION:-us-central1}"
SA="${GCP_SA:-egc-runner}"

# ─── One-time setup ──────────────────────────────────────────────────────────
setup() {
  gcloud projects create "$PROJECT" || true
  gcloud config set project "$PROJECT"

  # Enable APIs
  gcloud services enable \
    run.googleapis.com \
    cloudbuild.googleapis.com \
    cloudscheduler.googleapis.com \
    firestore.googleapis.com \
    secretmanager.googleapis.com

  # Firestore (native mode)
  gcloud firestore databases create --region="$REGION" || true

  # Service account
  gcloud iam service-accounts create "$SA" \
    --display-name="EGC Runner" || true

  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --role="roles/datastore.user"

  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --role="roles/run.invoker"

  # Store Gemini API key in Secret Manager
  echo "Enter your Gemini API key:"
  read -rs GEMINI_KEY
  echo "$GEMINI_KEY" | gcloud secrets create gemini-api-key \
    --data-file=- --replication-policy=automatic || \
  echo "$GEMINI_KEY" | gcloud secrets versions add gemini-api-key --data-file=-

  echo "Setup complete."
}

# ─── Deploy extractor (Cloud Run Job) ────────────────────────────────────────
deploy_extractor() {
  gcloud builds submit ./extractor \
    --tag "gcr.io/${PROJECT}/extractor:latest"

  gcloud run jobs create egc-extractor \
    --image "gcr.io/${PROJECT}/extractor:latest" \
    --region "$REGION" \
    --task-timeout 3600 \
    --max-retries 1 \
    --service-account "${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --set-env-vars "GOOGLE_CLOUD_PROJECT=${PROJECT}" \
    --set-secrets "GEMINI_API_KEY=gemini-api-key:latest" \
    || \
  gcloud run jobs update egc-extractor \
    --image "gcr.io/${PROJECT}/extractor:latest" \
    --region "$REGION" \
    --task-timeout 3600 \
    --max-retries 1 \
    --service-account "${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --set-env-vars "GOOGLE_CLOUD_PROJECT=${PROJECT}" \
    --set-secrets "GEMINI_API_KEY=gemini-api-key:latest"

  echo "Extractor deployed."
}

# ─── Schedule (Mon + Thu 10am UTC) ───────────────────────────────────────────
deploy_scheduler() {
  JOB_URI="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT}/jobs/egc-extractor:run"

  gcloud scheduler jobs create http egc-schedule \
    --schedule "0 10 * * 1,4" \
    --uri "$JOB_URI" \
    --oauth-service-account-email "${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --location "$REGION" \
    || \
  gcloud scheduler jobs update http egc-schedule \
    --schedule "0 10 * * 1,4" \
    --uri "$JOB_URI" \
    --oauth-service-account-email "${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --location "$REGION"

  echo "Scheduler deployed."
}

# ─── Deploy webserver (Cloud Run Service) ────────────────────────────────────
deploy_webserver() {
  gcloud builds submit ./webserver \
    --tag "gcr.io/${PROJECT}/webserver:latest"

  gcloud run deploy egc-webserver \
    --image "gcr.io/${PROJECT}/webserver:latest" \
    --region "$REGION" \
    --allow-unauthenticated \
    --min-instances 0 \
    --max-instances 3 \
    --memory 512Mi \
    --service-account "${SA}@${PROJECT}.iam.gserviceaccount.com" \
    --set-env-vars "GOOGLE_CLOUD_PROJECT=${PROJECT}"

  echo "Webserver deployed."
}

# ─── Entrypoint ──────────────────────────────────────────────────────────────
case "${1:-all}" in
  setup)       setup ;;
  extractor)   deploy_extractor ;;
  scheduler)   deploy_scheduler ;;
  webserver)   deploy_webserver ;;
  all)
    deploy_extractor
    deploy_scheduler
    deploy_webserver
    ;;
  *)
    echo "Usage: $0 [setup|extractor|scheduler|webserver|all]"
    exit 1
    ;;
esac
