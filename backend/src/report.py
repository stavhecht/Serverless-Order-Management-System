"""Create a PDF report of the business's deleted orders."""

import os
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import boto3
from botocore.config import Config
from fpdf import FPDF
from fpdf.fonts import FontFace

import backups
from api import api_handler, current_business, response

BUCKET = os.environ["FILES_BUCKET"]
LINK_SECONDS = 15 * 60
WORKERS = 20
# A table row cannot be taller than a page. The backup keeps the full text.
MAX_DESCRIPTION_LINES = 28
SHORT_DESCRIPTION = 250  # characters that always fit
FONTS = Path(__file__).parent / "fonts"

s3 = boto3.client("s3", config=Config(signature_version="s3v4", max_pool_connections=WORKERS))


@api_handler
def handler(event, context):
    business = current_business(event)
    now = datetime.now(timezone.utc)
    orders = read_backups(business["business_id"], now)

    # The business_id comes from the token, both here and when reading the
    # backups, so a report can only hold and expose this business's orders.
    key = f"reports/{business['business_id']}/{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}.pdf"
    s3.put_object(
        Bucket=BUCKET,
        Key=key,
        Body=render(business, orders, now),
        ContentType="application/pdf",
    )
    url = s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": BUCKET,
            "Key": key,
            "ResponseContentDisposition": f'attachment; filename="deleted-orders-{now:%Y-%m-%d}.pdf"',
        },
        ExpiresIn=LINK_SECONDS,
    )
    message = "Report created." if orders else "No deleted orders were found."
    return response(201, {
        "message": message,
        "order_count": len(orders),
        "download_url": url,
        "expires_in_seconds": LINK_SECONDS,
    })


def read_backups(business_id, now):
    # S3 can take a while to remove expired files, so skip them here as well.
    oldest = now - timedelta(days=backups.RETENTION_DAYS)
    pages = s3.get_paginator("list_objects_v2").paginate(
        Bucket=BUCKET, Prefix=backups.prefix(business_id)
    )
    keys = [
        item["Key"]
        for page in pages
        for item in page.get("Contents", [])
        if item["LastModified"] >= oldest
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        orders = list(pool.map(read_backup, keys))
    return sorted(orders, key=lambda order: order["deleted_date"], reverse=True)


def read_backup(key):
    text = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()
    return backups.from_text(text)


def render(business, orders, now):
    pdf = FPDF(orientation="landscape", format="A4")
    pdf.set_title("Deleted orders report")
    pdf.add_font("DejaVu", "", FONTS / "DejaVuSansCondensed.ttf")
    pdf.add_font("DejaVu", "B", FONTS / "DejaVuSansCondensed-Bold.ttf")
    names = [business["business_name"]]
    names += [order[field] for order in orders for field in ("customer_name", "product_description")]
    # Without shaping, Hebrew and Arabic print backwards. It is several times
    # slower, so other reports do not use it, and these get short descriptions.
    shaping = any(map(right_to_left, names))
    pdf.set_text_shaping(shaping)
    pdf.add_page()
    pdf.set_font("DejaVu", "B", 18)
    pdf.cell(0, 10, "Deleted orders report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", size=10)
    pdf.set_text_color(90)
    pdf.multi_cell(
        0,
        5.5,
        printable(pdf, f"{business['business_name']} ({business['business_email']})"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.multi_cell(
        0,
        5.5,
        f"Created {display_time(now.isoformat())} UTC. "
        f"Covers the last {backups.RETENTION_DAYS} days.",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_text_color(0)
    pdf.ln(5)

    if not orders:
        pdf.set_font("DejaVu", size=12)
        pdf.cell(0, 10, "No deleted orders were found.")
        return bytes(pdf.output())

    total = sum(Decimal(order["price"]) for order in orders)
    pdf.set_font("DejaVu", "B", 11)
    pdf.cell(0, 8, f"Orders: {len(orders)}     Total price: {total:,.2f}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    pdf.set_font("DejaVu", size=8.5)
    pdf.set_draw_color(200)
    with pdf.table(
        col_widths=(36, 29, 36, 72, 22, 29, 29),
        text_align=("LEFT", "LEFT", "LEFT", "LEFT", "RIGHT", "LEFT", "LEFT"),
        headings_style=FontFace(emphasis="BOLD", fill_color=(228, 236, 231)),
        line_height=5,
        padding=1.2,
    ) as table:
        table.row(("Order ID", "Deleted", "Customer", "Product", "Price", "Created", "Last updated"))
        for order in orders:
            table.row((
                order["order_id"],
                display_time(order["deleted_date"]),
                printable(pdf, order["customer_name"]),
                shorten(pdf, printable(pdf, order["product_description"]), shaping),
                f"{Decimal(order['price']):,.2f}",
                display_time(order["creation_date"]),
                display_time(order["last_modified_date"]),
            ))
    return bytes(pdf.output())


def display_time(value):
    return value[:16].replace("T", " ")


def right_to_left(text):
    return any(unicodedata.bidirectional(char) in ("R", "AL") for char in text)


def printable(pdf, text):
    """Show "?" for characters the font does not have, such as emoji and Chinese.

    Invisible marks (category Cf), which some apps add to copied names, are dropped.
    """
    font = pdf.current_font.cmap
    return "".join(
        char if ord(char) in font else "?"
        for char in unicodedata.normalize("NFC", text)
        if ord(char) in font or unicodedata.category(char) != "Cf"
    )


def shorten(pdf, text, shaping):
    if len(text) <= SHORT_DESCRIPTION:
        return text
    if shaping:
        return text[:SHORT_DESCRIPTION] + "…"
    # 74 mm is the width inside the Product column.
    lines = pdf.multi_cell(74, 5, text, dry_run=True, output="LINES")
    if len(lines) <= MAX_DESCRIPTION_LINES:
        return text
    return text[:sum(map(len, lines[:MAX_DESCRIPTION_LINES]))] + "…"
