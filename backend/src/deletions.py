"""Shared code for the functions that react to a deleted order."""

import logging
from datetime import datetime, timezone

from boto3.dynamodb.types import TypeDeserializer

logger = logging.getLogger()
logger.setLevel(logging.INFO)

deserializer = TypeDeserializer()


def process(event, action):
    """Run action(order) for the deleted order in an event from the stream.

    The template sends one record at a time, so when an action fails, Lambda
    retries that order alone. An action can run twice for the same order, so it
    should be safe to repeat.
    """
    for record in event["Records"]:
        action(deleted_order(record))


def deleted_order(record):
    change = record["dynamodb"]
    order = {name: deserializer.deserialize(value) for name, value in change["OldImage"].items()}
    deleted_at = datetime.fromtimestamp(change["ApproximateCreationDateTime"], timezone.utc)
    order["deleted_date"] = deleted_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    return order
