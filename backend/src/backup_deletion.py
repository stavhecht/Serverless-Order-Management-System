"""Save a deleted order as a TXT file in S3."""

import os

import boto3

import backups
from deletions import process

BUCKET = os.environ["FILES_BUCKET"]

s3 = boto3.client("s3")


def handler(event, context):
    return process(event, save)


def save(order):
    # The key depends only on the order, so a retry overwrites the same file.
    s3.put_object(
        Bucket=BUCKET,
        Key=backups.key(order),
        Body=backups.to_text(order).encode(),
        ContentType="text/plain; charset=utf-8",
    )
