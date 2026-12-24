import json
import os
import sys
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
os.environ.update(
    AWS_ACCESS_KEY_ID="test",
    AWS_SECRET_ACCESS_KEY="test",
    AWS_SESSION_TOKEN="test",
    AWS_DEFAULT_REGION="us-east-1",
    ORDERS_TABLE="orders",
    FILES_BUCKET="files",
    SCANS_TABLE="scans",
    TOPIC_ARN_PREFIX="arn:aws:sns:us-east-1:123456789012:test-deletions-",
)


@pytest.fixture(autouse=True)
def aws():
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="orders",
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": name, "AttributeType": "S"}
                for name in ("order_id", "business_id", "creation_date")
            ],
            KeySchema=[{"AttributeName": "order_id", "KeyType": "HASH"}],
            GlobalSecondaryIndexes=[{
                "IndexName": "business_id-creation_date-index",
                "KeySchema": [
                    {"AttributeName": "business_id", "KeyType": "HASH"},
                    {"AttributeName": "creation_date", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }],
        )
        boto3.client("dynamodb").create_table(
            TableName="scans",
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "business_day", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "business_day", "KeyType": "HASH"}],
        )
        boto3.client("s3").create_bucket(Bucket="files")
        yield


@pytest.fixture
def call():
    """Call an API function the way API Gateway does, as the given business."""

    def _call(handler, method, business="alice", order_id=None, query=None, body=None):
        result = handler({
            "httpMethod": method,
            "pathParameters": {"order_id": order_id} if order_id else None,
            "queryStringParameters": query,
            "body": body if body is None or isinstance(body, str) else json.dumps(body),
            "requestContext": {"authorizer": {"claims": {
                "sub": business, "email": f"{business}@example.com", "name": f"{business} shop",
            }}},
        }, None)
        return result["statusCode"], json.loads(result["body"])

    return _call
