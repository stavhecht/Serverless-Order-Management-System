"""Extension: read the details of an order from a photo with Amazon Textract.

The result only fills in the form. Nothing is saved until the user has checked
the details and created the order.
"""

import base64
import os
import re
import time
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Attr

from api import ApiError, api_handler, current_business, json_body, response

MAX_IMAGE_BYTES = 4 * 1024 * 1024
DAILY_LIMIT = 50  # photos per business, because Textract charges for each one
QUESTIONS = {
    "customer_name": "What is the name of the customer?",
    "product_description": "What product or items were ordered?",
    "price": "What is the total price?",
}

textract = boto3.client("textract")
scans = boto3.resource("dynamodb").Table(os.environ["SCANS_TABLE"])


@api_handler
def handler(event, context):
    image = decode_image(json_body(event).get("image"))
    count_scan(current_business(event)["business_id"])
    try:
        result = textract.analyze_document(
            Document={"Bytes": image},
            FeatureTypes=["QUERIES"],
            QueriesConfig={
                "Queries": [{"Text": text, "Alias": name} for name, text in QUESTIONS.items()]
            },
        )
    except (
        textract.exceptions.UnsupportedDocumentException,
        textract.exceptions.BadDocumentException,
        textract.exceptions.DocumentTooLargeException,
    ):
        raise ApiError(400, "The image could not be read. Use a clear JPEG or PNG photo.") from None

    answers = read_answers(result["Blocks"])
    return response(200, {
        "customer_name": answers.get("customer_name"),
        "product_description": answers.get("product_description"),
        "price": parse_price(answers.get("price")),
    })


def count_scan(business_id):
    """Count and check in one operation, so scans sent together cannot pass the limit."""
    try:
        scans.update_item(
            Key={"business_day": f"{business_id}#{datetime.now(timezone.utc):%Y-%m-%d}"},
            UpdateExpression="ADD scan_count :one SET expires_at = :expires_at",
            ConditionExpression=Attr("scan_count").not_exists() | Attr("scan_count").lt(DAILY_LIMIT),
            ExpressionAttributeValues={":one": 1, ":expires_at": int(time.time()) + 2 * 24 * 60 * 60},
        )
    except scans.meta.client.exceptions.ConditionalCheckFailedException:
        raise ApiError(429, f"You can scan {DAILY_LIMIT} photos a day. Type in the details instead.") from None


def decode_image(value):
    if not isinstance(value, str) or not value:
        raise ApiError(400, "image must be a base64-encoded JPEG or PNG.")
    try:
        image = base64.b64decode(value, validate=True)
    except ValueError:
        raise ApiError(400, "image must be a base64-encoded JPEG or PNG.") from None
    if len(image) > MAX_IMAGE_BYTES:
        raise ApiError(400, "The image must be smaller than 4 MB.")
    if not image.startswith((b"\xff\xd8\xff", b"\x89PNG")):
        raise ApiError(400, "image must be a base64-encoded JPEG or PNG.")
    return image


def read_answers(blocks):
    """Match each QUERY block to its most confident QUERY_RESULT block."""
    by_id = {block["Id"]: block for block in blocks}
    answers = {}
    for block in blocks:
        if block["BlockType"] != "QUERY":
            continue
        results = [
            by_id[result_id]
            for relation in block.get("Relationships", [])
            if relation["Type"] == "ANSWER"
            for result_id in relation["Ids"]
        ]
        if results:
            best = max(results, key=lambda result: result["Confidence"])
            answers[block["Query"]["Alias"]] = best["Text"]
    return answers


def parse_price(text):
    """Turn text such as "$1,250.00" into 1250.0, or None when it is unclear.

    "12,50", ".50" or "2 x 40 = 80" could be misread, so the user types those in.
    """
    numbers = re.findall(r"[.,]?\d[\d.,]*", text or "")
    if len(numbers) != 1 or not re.fullmatch(r"(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?[.,]?", numbers[0]):
        return None
    return float(numbers[0].rstrip(".,").replace(",", ""))
