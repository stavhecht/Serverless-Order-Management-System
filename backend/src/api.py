"""Shared code for the functions behind API Gateway."""

import base64
import json
import logging
from decimal import Decimal
from functools import wraps

logger = logging.getLogger()
logger.setLevel(logging.INFO)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def response(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body, default=_to_json),
    }


def _to_json(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Cannot serialize {type(value)}")


def api_handler(func):
    """Turn ApiError into its HTTP response and hide unexpected errors."""

    @wraps(func)
    def wrapper(event, context):
        try:
            return func(event, context)
        except ApiError as error:
            return response(error.status, {"message": error.message})
        except Exception:
            logger.exception("Unhandled error")
            return response(500, {"message": "Something went wrong. Please try again."})

    return wrapper


def current_business(event):
    """Identify the business from the token that API Gateway already verified.

    Nothing the client writes in the URL or the body is used here, so a user
    cannot act as another business.
    """
    claims = event["requestContext"]["authorizer"]["claims"]
    return {
        "business_id": claims["sub"],
        "business_email": claims["email"],
        "business_name": claims.get("name", ""),
    }


def json_body(event):
    raw = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw)
        # Decimal, because DynamoDB does not accept floats.
        body = json.loads(raw, parse_float=Decimal)
    except ValueError:
        raise ApiError(400, "The request body must be valid JSON.") from None
    if not isinstance(body, dict):
        raise ApiError(400, "The request body must be a JSON object.")
    return body
