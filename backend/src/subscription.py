"""Subscribe to and unsubscribe from emails about deleted orders.

Each business has its own SNS topic, named after its business_id. An email can
therefore only reach that business, and its subscription is found without
searching through the subscriptions of every other business.
"""

import os

import boto3

from api import api_handler, current_business, response

TOPIC_ARN_PREFIX = os.environ["TOPIC_ARN_PREFIX"]

sns = boto3.client("sns")


@api_handler
def handler(event, context):
    business = current_business(event)
    email = business["business_email"]
    topic_arn = TOPIC_ARN_PREFIX + business["business_id"]
    method = event["httpMethod"]

    if method == "POST":
        status = subscribe(topic_arn, email)
    elif method == "DELETE":
        # Deleting the topic also cancels a subscription that was never
        # confirmed, which SNS does not allow with Unsubscribe.
        sns.delete_topic(TopicArn=topic_arn)
        status = "not_subscribed"
    else:
        status = subscription_status(topic_arn, email)
    return response(200, {"status": status, "email": email})


def subscribe(topic_arn, email):
    # Both calls are safe to repeat. While the subscription is unconfirmed,
    # subscribing again makes SNS send a new confirmation email.
    sns.create_topic(Name=topic_arn.rsplit(":", 1)[1])
    if subscription_status(topic_arn, email) == "subscribed":
        return "subscribed"
    sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email)
    return "pending_confirmation"


def subscription_status(topic_arn, email):
    try:
        subscriptions = sns.list_subscriptions_by_topic(TopicArn=topic_arn)["Subscriptions"]
    except sns.exceptions.NotFoundException:
        return "not_subscribed"
    for subscription in subscriptions:
        # SNS lists a subscription cancelled from the email link as "Deleted" for days.
        if subscription["SubscriptionArn"] == "Deleted":
            continue
        if subscription["Endpoint"].lower() == email.lower():
            confirmed = subscription["SubscriptionArn"].startswith("arn:")
            return "subscribed" if confirmed else "pending_confirmation"
    return "not_subscribed"
