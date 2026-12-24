#!/usr/bin/env bash
# Writes web/config.js from environment variables. These values are not secret.
set -euo pipefail
cat > "$(dirname "$0")/config.js" <<EOF
window.APP_CONFIG = {
  apiUrl: "${API_URL:?Set API_URL}",
  region: "${AWS_APP_REGION:?Set AWS_APP_REGION}",
  clientId: "${USER_POOL_CLIENT_ID:?Set USER_POOL_CLIENT_ID}",
};
EOF
