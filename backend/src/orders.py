"""Create, read, list, update and delete orders."""

import base64
import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from api import ApiError, api_handler, current_business, json_body, response

INDEX = "business_id-creation_date-index"
TEXT_LIMITS = {"customer_name": 100, "product_description": 1000}
FIELDS = {*TEXT_LIMITS, "price"}
MAX_PRICE = Decimal("1000000000")
PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


@api_handler
def handler(event, context):
    business = current_business(event)
    order_id = (event.get("pathParameters") or {}).get("order_id")
    method = event["httpMethod"]

    if order_id is None:
        if method == "POST":
            return response(201, create_order(business, json_body(event)))
        return response(200, list_orders(business, event.get("queryStringParameters") or {}))

    if method == "GET":
        return response(200, get_order(business, order_id))
    if method == "PATCH":
        return response(200, update_order(business, order_id, json_body(event)))
    delete_order(business, order_id)
    return response(200, {"message": "Order deleted.", "order_id": order_id})


def create_order(business, body):
    fields = validate(body)
    missing = sorted(FIELDS - fields.keys())
    if missing:
        raise ApiError(400, f"Missing fields: {', '.join(missing)}.")

    now = timestamp()
    order = {
        "order_id": str(uuid.uuid4()),
        "business_id": business["business_id"],
        "business_email": business["business_email"],
        **fields,
        "creation_date": now,
        "last_modified_date": now,
    }
    table.put_item(Item=order)
    return order


def get_order(business, order_id):
    order = table.get_item(Key={"order_id": order_id}, ConsistentRead=True).get("Item")
    # The same answer for "missing" and "not yours", so that order IDs of other
    # businesses cannot be discovered.
    if order is None or order["business_id"] != business["business_id"]:
        raise not_found()
    return order


def list_orders(business, params):
    """Newest first, one page at a time, reading only this business's orders."""
    query = {
        "IndexName": INDEX,
        "KeyConditionExpression": Key("business_id").eq(business["business_id"]),
        "ScanIndexForward": False,
        "Limit": page_limit(params.get("limit")),
    }
    if params.get("next_token"):
        query["ExclusiveStartKey"] = {
            **decode_token(params["next_token"]),
            "business_id": business["business_id"],
        }
    page = table.query(**query)
    return {"orders": page["Items"], "next_token": encode_token(page.get("LastEvaluatedKey"))}


def update_order(business, order_id, body):
    fields = validate(body)
    if not fields:
        raise ApiError(400, f"Provide at least one of: {', '.join(sorted(FIELDS))}.")

    fields["last_modified_date"] = timestamp()
    with owned_order():
        result = table.update_item(
            Key={"order_id": order_id},
            UpdateExpression="SET " + ", ".join(f"#{name} = :{name}" for name in fields),
            ExpressionAttributeNames={f"#{name}": name for name in fields},
            ExpressionAttributeValues={f":{name}": value for name, value in fields.items()},
            ConditionExpression=Attr("business_id").eq(business["business_id"]),
            ReturnValues="ALL_NEW",
        )
    return result["Attributes"]


def delete_order(business, order_id):
    """Delete the order. The email and the backup start from the table's stream."""
    with owned_order():
        table.delete_item(
            Key={"order_id": order_id},
            ConditionExpression=Attr("business_id").eq(business["business_id"]),
        )


class owned_order:
    """Report a failed ownership condition as "not found".

    Ownership is checked by DynamoDB in the same operation as the write, so
    there is no gap between the check and the change.
    """

    def __enter__(self):
        return self

    def __exit__(self, exc_type, error, traceback):
        if (
            isinstance(error, ClientError)
            and error.response["Error"]["Code"] == "ConditionalCheckFailedException"
        ):
            raise not_found() from None


def not_found():
    return ApiError(404, "Order not found.")


def validate(body):
    unknown = sorted(body.keys() - FIELDS)
    if unknown:
        raise ApiError(400, f"These fields cannot be set: {', '.join(unknown)}.")

    fields = {}
    for name, limit in TEXT_LIMITS.items():
        if name in body:
            if not isinstance(body[name], str):
                raise ApiError(400, f"{name} must be text.")
            # One line of text: this also keeps the backup file one line per field.
            value = " ".join(body[name].split())
            if not 1 <= len(value) <= limit:
                raise ApiError(400, f"{name} must have 1 to {limit} characters.")
            fields[name] = value
    if "price" in body:
        fields["price"] = validate_price(body["price"])
    return fields


def validate_price(value):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ApiError(400, "price must be a number.")
    price = Decimal(value)
    if not 0 <= price <= MAX_PRICE:
        raise ApiError(400, f"price must be between 0 and {MAX_PRICE}.")
    if price != round(price, 2):
        raise ApiError(400, "price can have at most 2 decimal places.")
    return round(price, 2)


def timestamp():
    # A fixed width, so that sorting the text sorts by time.
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def page_limit(value):
    if value is None:
        return PAGE_SIZE
    if not (value.isascii() and value.isdigit() and 1 <= int(value) <= MAX_PAGE_SIZE):
        raise ApiError(400, f"limit must be a number from 1 to {MAX_PAGE_SIZE}.")
    return int(value)


def encode_token(key):
    if not key:
        return None
    position = [key["order_id"], key["creation_date"]]
    return base64.urlsafe_b64encode(json.dumps(position).encode()).decode()


def decode_token(token):
    try:
        order_id, creation_date = json.loads(base64.urlsafe_b64decode(token))
        if not (order_id and creation_date and isinstance(order_id, str) and isinstance(creation_date, str)):
            raise ValueError
    except (ValueError, TypeError):
        raise ApiError(400, "next_token is not valid.") from None
    return {"order_id": order_id, "creation_date": creation_date}
