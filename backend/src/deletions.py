"""Shared code for the functions that react to a deleted order."""

import logging
from datetime import datetime, timezone

from boto3.dynamodb.types import TypeDeserializer

logger = logging.getLogger()
logger.setLevel(logging.INFO)

deserializer = TypeDeserializer()


def process(event, action):
    """Run action(order) for each deleted order in a batch from the stream.

    After a failure, Lambda retries from the failed record onward. An action
    can run twice for the same order, so it should be safe to repeat.
    """
    for record in event["Records"]:
        try:
            action(deleted_order(record))
        except Exception:
            logger.exception("Failed to process a deleted order")
            return {
                "batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]
            }
    return {"batchItemFailures": []}


def deleted_order(record):
    change = record["dynamodb"]
    order = {name: deserializer.deserialize(value) for name, value in change["OldImage"].items()}
    deleted_at = datetime.fromtimestamp(change["ApproximateCreationDateTime"], timezone.utc)
    order["deleted_date"] = deleted_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    return order
