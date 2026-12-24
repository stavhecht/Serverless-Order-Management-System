"""Extension: read the details of an order from a photo with Amazon Textract.

The result only fills in the form. Nothing is saved until the user has checked
the details and created the order.
"""

import base64
import re

import boto3

from api import ApiError, api_handler, json_body, response

MAX_IMAGE_BYTES = 4 * 1024 * 1024
QUESTIONS = {
    "customer_name": "What is the name of the customer?",
    "product_description": "What product or items were ordered?",
    "price": "What is the total price?",
}

textract = boto3.client("textract")


@api_handler
def handler(event, context):
    image = decode_image(json_body(event).get("image"))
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
    """Turn text such as "$1,250.00" into 1250.0."""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    return round(float(match.group().replace(",", "")), 2) if match else None
