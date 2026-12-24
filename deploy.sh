#!/usr/bin/env bash
# Deploys the backend. Run it in AWS CloudShell, or anywhere with the AWS CLI,
# Python 3 with pip, and Learner Lab credentials. The first time, set ALERT_EMAIL;
# later deployments keep that address.
set -euo pipefail
cd "$(dirname "$0")"

STACK="order-management"
REGION="${AWS_REGION:-us-east-1}"
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
ARTIFACTS="$STACK-deploy-$ACCOUNT-$REGION"
aws s3api head-bucket --bucket "$ARTIFACTS" >/dev/null 2>&1 || aws s3 mb "s3://$ARTIFACTS"

echo "Building the PDF library layer..."
rm -rf backend/build
# Always download packages for the Lambda runtime, whatever this machine runs.
python3 -m pip install --quiet --requirement backend/requirements-report.txt \
  --target backend/build/pdf-layer/python \
  --python-version 3.13 --implementation cp --only-binary=:all: \
  --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64

echo "Deploying to $REGION..."
aws cloudformation package --template-file backend/template.yaml \
  --s3-bucket "$ARTIFACTS" --output-template-file backend/build/packaged.yaml >/dev/null
aws cloudformation deploy --template-file backend/build/packaged.yaml --stack-name "$STACK" \
  --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --no-fail-on-empty-changeset \
  ${ALERT_EMAIL:+--parameter-overrides "AlertEmail=$ALERT_EMAIL"}

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
export API_URL AWS_APP_REGION USER_POOL_CLIENT_ID
API_URL="$(output ApiUrl)"
AWS_APP_REGION="$REGION"
USER_POOL_CLIENT_ID="$(output UserPoolClientId)"
bash web/write-config.sh # lets you run the web app locally too

cat <<EOF

Done. Set these environment variables in Amplify Hosting:

  API_URL=$API_URL
  AWS_APP_REGION=$AWS_APP_REGION
  USER_POOL_CLIENT_ID=$USER_POOL_CLIENT_ID
EOF
