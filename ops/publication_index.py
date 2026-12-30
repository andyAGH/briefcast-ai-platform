"""Add the sparse publication index without rewriting historical episode content."""

from email.utils import parsedate_to_datetime

import boto3
from boto3.dynamodb.conditions import Key

INDEX = "by-publication"
FIELDS = ["published_at", "title", "summary", "duration_ms", "size_bytes", "status"]
SCHEMA = [
    dict(AttributeName="feed_id", KeyType="HASH"),
    dict(AttributeName="published_epoch", KeyType="RANGE"),
]


def migrate(session):
    if session.region_name != "ap-south-1":
        raise ValueError("Check region")
    table = session.resource("dynamodb").Table("briefcast-episodes")
    indexes = {i["IndexName"]: i for i in table.global_secondary_indexes or []}
    if INDEX in indexes:
        current = indexes[INDEX]
        if current["KeySchema"] != SCHEMA or set(
            current["Projection"].get("NonKeyAttributes", [])
        ) != set(FIELDS):
            raise ValueError("Unexpected index schema")
    elif table.billing_mode_summary["BillingMode"] == "PAY_PER_REQUEST":
        table.update(
            AttributeDefinitions=[
                dict(AttributeName="feed_id", AttributeType="S"),
                dict(AttributeName="published_epoch", AttributeType="N"),
            ],
            GlobalSecondaryIndexUpdates=[
                dict(
                    Create=dict(
                        IndexName=INDEX,
                        KeySchema=SCHEMA,
                        Projection=dict(ProjectionType="INCLUDE", NonKeyAttributes=FIELDS),
                    )
                )
            ],
        )
    else:
        raise ValueError("Review provisioned capacity")

    count = 0
    args = dict(KeyConditionExpression=Key("feed_id").eq("technology"), ConsistentRead=True)
    while True:
        page = table.query(**args)
        for row in page["Items"]:
            if row["status"] != "private_ready":
                continue
            stamp = parsedate_to_datetime(row["published_at"])
            if stamp.tzinfo is None:
                raise ValueError("Missing timezone")
            value = int(stamp.timestamp())
            if row.get("published_epoch") == value:
                continue
            table.update_item(
                Key={k: row[k] for k in ("feed_id", "episode_id")},
                UpdateExpression="SET published_epoch = :ts",
                ConditionExpression="published_at = :old AND attribute_not_exists(published_epoch)",
                ExpressionAttributeValues={":old": row["published_at"], ":ts": value},
            )
            count += 1
        if not page.get("LastEvaluatedKey"):
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    table.reload()
    print(
        "Backfilled",
        count,
        "index",
        next(i["IndexStatus"] for i in table.global_secondary_indexes if i["IndexName"] == INDEX),
    )


if __name__ == "__main__":
    migrate(boto3.Session(profile_name="briefcast"))
