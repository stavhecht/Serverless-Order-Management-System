"""Email the business owner about a deleted order, if they subscribed."""

import os

import boto3

from deletions import logger, process

TOPIC_ARN_PREFIX = os.environ["TOPIC_ARN_PREFIX"]

sns = boto3.client("sns")


def handler(event, context):
    return process(event, notify)


def notify(order):
    message = "\n".join([
        "An order was deleted from your business.",
        "",
        f"Order ID: {order['order_id']}",
        f"Customer: {order['customer_name']}",
        f"Product: {order['product_description']}",
        f"Price: {order['price']:.2f}",
        f"Created: {order['creation_date']}",
        f"Last updated: {order['last_modified_date']}",
        f"Deleted: {order['deleted_date']}",
    ])
    try:
        sns.publish(
            TopicArn=TOPIC_ARN_PREFIX + order["business_id"],
            Subject="An order was deleted",
            Message=message,
        )
    except sns.exceptions.NotFoundException:
        # The topic exists only while the business is subscribed.
        logger.info("Business is not subscribed, no email sent")
