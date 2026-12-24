import io
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import boto3
import pytest
from boto3.dynamodb.types import TypeSerializer
from decimal import Decimal
from moto.core import DEFAULT_ACCOUNT_ID
from moto.sns import sns_backends
from pypdf import PdfReader

import backup_deletion
import backups
import notify_deletion
import report
import subscription


def deleted(order_id="o1", business="alice", **changes):
    order = {
        "order_id": order_id,
        "business_id": business,
        "business_email": f"{business}@example.com",
        "customer_name": "Dana: “VIP”",
        "product_description": "2 chairs",
        "price": Decimal("1120.50"),
        "creation_date": "2026-12-01T10:00:00.000000Z",
        "last_modified_date": "2026-12-02T10:00:00.000000Z",
        **changes,
    }
    serialize = TypeSerializer().serialize
    return {"eventName": "REMOVE", "dynamodb": {
        "SequenceNumber": order_id,
        "ApproximateCreationDateTime": datetime.now(timezone.utc).timestamp(),
        "OldImage": {name: serialize(value) for name, value in order.items()},
    }}


def sent():
    backend = sns_backends[DEFAULT_ACCOUNT_ID]["us-east-1"]
    return [note for topic in backend.topics.values() for note in topic.sent_notifications]


def pdf_text(body):
    key = body["download_url"].split("amazonaws.com/")[1].split("?")[0]
    data = boto3.client("s3").get_object(Bucket="files", Key=key)["Body"].read()
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def test_subscribe_and_unsubscribe(call):
    assert call(subscription.handler, "GET")[1]["status"] == "not_subscribed"
    call(subscription.handler, "POST")
    assert call(subscription.handler, "GET")[1] == {"status": "subscribed", "email": "alice@example.com"}
    assert call(subscription.handler, "GET", business="bob")[1]["status"] == "not_subscribed"
    assert call(subscription.handler, "DELETE")[1]["status"] == "not_subscribed"
    assert call(subscription.handler, "GET")[1]["status"] == "not_subscribed"
    assert call(subscription.handler, "DELETE")[0] == 200  # safe to repeat


def test_unconfirmed_subscription_is_pending():
    listed = {"Subscriptions": [{"Endpoint": "alice@example.com", "SubscriptionArn": "PendingConfirmation"}]}
    with patch.object(subscription.sns, "list_subscriptions_by_topic", return_value=listed):
        assert subscription.subscription_status("arn", "alice@example.com") == "pending_confirmation"


def test_subscription_cancelled_from_the_email_is_ignored():
    old = {"Endpoint": "alice@example.com", "SubscriptionArn": "Deleted"}
    new = {"Endpoint": "alice@example.com", "SubscriptionArn": "arn:aws:sns:us-east-1:1:t:1"}
    for listed, status in (([old], "not_subscribed"), ([old, new], "subscribed")):
        with patch.object(subscription.sns, "list_subscriptions_by_topic", return_value={"Subscriptions": listed}):
            assert subscription.subscription_status("arn", "alice@example.com") == status


def test_email_goes_only_to_the_subscribed_business(call):
    call(subscription.handler, "POST")
    notify_deletion.handler({"Records": [deleted("o1"), deleted("o2", "bob")]}, None)
    [note] = sent()
    assert "Order ID: o1" in note[1]
    assert "Price: 1120.50" in note[1]


def test_failure_reaches_lambda_so_it_retries():
    with patch.object(backup_deletion.s3, "put_object", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            backup_deletion.handler({"Records": [deleted()]}, None)


def test_backup_is_a_readable_text_file():
    backup_deletion.handler({"Records": [deleted()]}, None)
    saved = boto3.client("s3").get_object(Bucket="files", Key="backups/alice/o1.txt")["Body"].read().decode()
    assert "business_id: alice\n" in saved
    assert backups.from_text(saved)["customer_name"] == "Dana: “VIP”"


def test_report_contains_only_this_business(call):
    backup_deletion.handler({"Records": [
        deleted("alice-order"), deleted("alice-second", product_description="Café ☕ table"),
        deleted("bob-order", "bob"),
    ]}, None)
    status, body = call(report.handler, "POST")
    assert (status, body["order_count"]) == (201, 2)
    assert "/reports/alice/" in body["download_url"]
    text = pdf_text(body)
    assert "alice-order" in text and "2,241.00" in text and "Dana: “VIP”" in text
    assert "bob" not in text


def test_report_without_deleted_orders(call):
    status, body = call(report.handler, "POST")
    assert (status, body["order_count"]) == (201, 0)
    assert "No deleted orders were found" in body["message"]
    assert "No deleted orders were found" in pdf_text(body)


def test_report_skips_expired_backups():
    backup_deletion.handler({"Records": [deleted()]}, None)
    now = datetime.now(timezone.utc)
    assert len(report.read_backups("alice", now + timedelta(days=29))) == 1
    assert report.read_backups("alice", now + timedelta(days=31)) == []


def test_large_report_spans_pages(call):
    long = "word " * 199
    backup_deletion.handler({"Records": [deleted(f"o{n}", product_description=long.strip()) for n in range(12)]}, None)
    assert call(report.handler, "POST")[1]["order_count"] == 12


def test_report_prints_names_in_other_alphabets(call):
    backup_deletion.handler({"Records": [
        deleted("o1", customer_name="דנה לוי"), deleted("o2", customer_name="Łukasz"),
    ]}, None)
    text = pdf_text(call(report.handler, "POST")[1])
    assert "דנה" in text and "Łukasz" in text


def test_report_shows_characters_missing_from_the_font(call):
    backup_deletion.handler({"Records": [deleted(product_description="2 漢 tables")]}, None)
    assert "2 ? tables" in pdf_text(call(report.handler, "POST")[1])


def test_report_drops_invisible_marks_from_pasted_names(call):
    backup_deletion.handler({"Records": [deleted(customer_name="\u2068דנה\u2069")]}, None)
    text = pdf_text(call(report.handler, "POST")[1])
    assert "דנה" in text and "?" not in text


def test_hebrew_report_keeps_descriptions_short(call):
    backup_deletion.handler({"Records": [deleted(product_description="שלום " * 50 + "END")]}, None)
    text = pdf_text(call(report.handler, "POST")[1])
    assert "…" in text and "END" not in text


def test_report_marks_a_shortened_description(call):
    backup_deletion.handler({"Records": [deleted(product_description="x" * 1000)]}, None)
    assert "…" not in pdf_text(call(report.handler, "POST")[1])
    backup_deletion.handler({"Records": [deleted(product_description="W" * 1000)]}, None)
    assert "…" in pdf_text(call(report.handler, "POST")[1])


@pytest.mark.parametrize("text", ["W" * 1000, "€" * 1000, "€5 " * 333, "שלום " * 200, "‱" * 1000, ("W" * 15 + " ") * 62])
def test_report_fits_the_tallest_description(call, text):
    backup_deletion.handler({"Records": [deleted(product_description=text)]}, None)
    assert call(report.handler, "POST")[0] == 201


def test_hebrew_report_with_a_description_of_only_symbols(call):
    backup_deletion.handler({"Records": [deleted(customer_name="דנה", product_description="-" * 1000)]}, None)
    assert call(report.handler, "POST")[0] == 201
