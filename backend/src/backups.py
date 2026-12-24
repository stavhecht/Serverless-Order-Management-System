"""The format and location of the backup files."""

FIELDS = (
    "order_id",
    "business_id",
    "business_email",
    "customer_name",
    "product_description",
    "price",
    "creation_date",
    "last_modified_date",
    "deleted_date",
)
RETENTION_DAYS = 30


def prefix(business_id):
    return f"backups/{business_id}/"


def key(order):
    return f"{prefix(order['business_id'])}{order['order_id']}.txt"


def to_text(order):
    """One "name: value" line per field. Orders never contain line breaks."""
    return "".join(f"{name}: {order[name]}\n" for name in FIELDS)


def from_text(text):
    return dict(line.split(": ", 1) for line in text.split("\n") if line)
