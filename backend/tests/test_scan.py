import base64
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import boto3
import pytest

import scan

IMAGE = base64.b64encode(b"\xff\xd8\xff photo").decode()


def query(name, answers):
    ids = [f"{name}-{n}" for n in range(len(answers))]
    block = {"Id": name, "BlockType": "QUERY", "Query": {"Alias": name}}
    if ids:
        block["Relationships"] = [{"Type": "ANSWER", "Ids": ids}]
    return [block] + [
        {"Id": id_, "BlockType": "QUERY_RESULT", "Text": text, "Confidence": confidence}
        for id_, (text, confidence) in zip(ids, answers)
    ]


def test_scan_returns_the_most_confident_answers(call):
    blocks = [
        {"Id": "page", "BlockType": "PAGE"},
        *query("customer_name", [("Dan", 40), ("Dana Levi", 95)]),
        *query("product_description", []),
        *query("price", [("$1,250.00", 90)]),
    ]
    with patch.object(scan.textract, "analyze_document", return_value={"Blocks": blocks}):
        assert call(scan.handler, "POST", body={"image": IMAGE}) == (200, {
            "customer_name": "Dana Levi", "product_description": None, "price": 1250.0,
        })


def test_each_business_has_its_own_daily_limit(call, monkeypatch):
    monkeypatch.setattr(scan, "DAILY_LIMIT", 2)
    with patch.object(scan.textract, "analyze_document", return_value={"Blocks": []}) as textract:
        statuses = [call(scan.handler, "POST", body={"image": IMAGE})[0] for _ in range(4)]
        assert statuses == [200, 200, 429, 429]
        assert textract.call_count == 2  # a refused scan costs nothing
        assert call(scan.handler, "POST", business="bob", body={"image": IMAGE})[0] == 200


def test_only_todays_scans_count(call, monkeypatch):
    monkeypatch.setattr(scan, "DAILY_LIMIT", 1)
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    boto3.client("s3").put_object(Bucket="files", Key=f"scans/alice/{yesterday:%Y-%m-%d}/old")
    with patch.object(scan.textract, "analyze_document", return_value={"Blocks": []}):
        statuses = [call(scan.handler, "POST", body={"image": IMAGE})[0] for _ in range(2)]
    assert statuses == [200, 429]


def test_unreadable_image(call):
    error = scan.textract.exceptions.UnsupportedDocumentException({"Error": {}}, "AnalyzeDocument")
    with patch.object(scan.textract, "analyze_document", side_effect=error):
        assert call(scan.handler, "POST", body={"image": IMAGE})[0] == 400


@pytest.mark.parametrize("image", [None, "", 5, "%%%", base64.b64encode(b"%PDF-1.7").decode()])
def test_invalid_images_are_rejected(call, image):
    assert call(scan.handler, "POST", body={"image": image})[0] == 400


@pytest.mark.parametrize("text, price", [
    ("₪ 80", 80), ("Total: 12.5 USD", 12.5), ("$1,250.00.", 1250), ("free", None), (None, None),
    # Unclear, so the user types it in instead of getting a wrong price.
    ("12,50", None), ("1.250,00", None), ("1 250", None), ("2 x 40 = 80", None), ("$.99", None),
])
def test_parse_price(text, price):
    assert scan.parse_price(text) == price
