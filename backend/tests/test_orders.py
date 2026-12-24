import base64
import json

import pytest

import orders

ORDER = {"customer_name": "Dana", "product_description": "2 chairs", "price": 120.5}


@pytest.fixture
def order(call):
    status, body = call(orders.handler, "POST", body=ORDER)
    assert status == 201
    return body


def test_create_takes_the_business_from_the_token(call, order):
    assert order["business_id"] == "alice"
    assert order["business_email"] == "alice@example.com"
    assert order["price"] == 120.5
    assert order["creation_date"] == order["last_modified_date"]
    assert call(orders.handler, "GET", order_id=order["order_id"]) == (200, order)


@pytest.mark.parametrize("change", [
    {"business_id": "bob"},
    {"order_id": "1"},
    {"price": -1},
    {"price": 1.234},
    {"price": "12"},
    {"price": True},
    {"price": 1e400},
    {"customer_name": "  "},
    {"customer_name": 5},
    {"product_description": "x" * 1001},
])
def test_invalid_fields_are_rejected(call, order, change):
    assert call(orders.handler, "POST", body={**ORDER, **change})[0] == 400
    assert call(orders.handler, "PATCH", order_id=order["order_id"], body=change)[0] == 400


@pytest.mark.parametrize("body", [
    None, "not json", "[]", "{}", '{"price": NaN}',
    '{"customer_name": "a", "product_description": "b", "price": NaN}',
    '{"customer_name": "a", "product_description": "b", "price": 1e999999999}',
])
def test_invalid_bodies_are_rejected(call, body):
    assert call(orders.handler, "POST", body=body)[0] == 400


def test_update_changes_only_the_given_fields(call, order):
    status, updated = call(orders.handler, "PATCH", order_id=order["order_id"], body={"price": 99})
    assert status == 200
    assert updated == {**order, "price": 99, "last_modified_date": updated["last_modified_date"]}
    assert updated["last_modified_date"] > order["last_modified_date"]


def test_delete(call, order):
    assert call(orders.handler, "DELETE", order_id=order["order_id"])[0] == 200
    assert call(orders.handler, "GET", order_id=order["order_id"])[0] == 404
    assert call(orders.handler, "DELETE", order_id=order["order_id"])[0] == 404


def test_another_business_cannot_reach_the_order(call, order):
    order_id = order["order_id"]
    assert call(orders.handler, "GET", business="bob", order_id=order_id)[0] == 404
    assert call(orders.handler, "PATCH", business="bob", order_id=order_id, body={"price": 1})[0] == 404
    assert call(orders.handler, "DELETE", business="bob", order_id=order_id)[0] == 404
    assert call(orders.handler, "GET", business="bob")[1]["orders"] == []
    assert call(orders.handler, "GET", order_id=order_id) == (200, order)


def test_update_does_not_create_a_missing_order(call):
    assert call(orders.handler, "PATCH", order_id="missing", body={"price": 1})[0] == 404
    assert call(orders.handler, "GET")[1]["orders"] == []


def test_list_is_sorted_and_paged(call):
    ids = [call(orders.handler, "POST", body=ORDER)[1]["order_id"] for _ in range(5)]
    call(orders.handler, "POST", business="bob", body=ORDER)

    seen, token = [], None
    while True:
        query = {"limit": "2", **({"next_token": token} if token else {})}
        status, page = call(orders.handler, "GET", query=query)
        assert status == 200
        seen += [order["order_id"] for order in page["orders"]]
        token = page["next_token"]
        if not token:
            break
    assert seen == ids[::-1]


@pytest.mark.parametrize("query", [
    {"limit": "0"}, {"limit": "101"}, {"limit": "x"},
    {"next_token": "x"}, {"next_token": "é"},
    {"next_token": base64.urlsafe_b64encode(json.dumps([1, 2]).encode()).decode()},
])
def test_invalid_paging_is_rejected(call, query):
    assert call(orders.handler, "GET", query=query)[0] == 400
