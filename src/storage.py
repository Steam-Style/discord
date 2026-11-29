"""
What the feeds have posted, kept in a small SQLite file so nothing is announced twice and failed posts are retried.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
create table if not exists state (
    key text primary key,
    value text not null
);
create table if not exists announcements (
    item_id integer not null,
    feed text not null,
    item text not null,
    added_at text,
    status text not null default 'pending',
    message_id text,
    primary key (item_id, feed)
);
create table if not exists messages (
    message_id text primary key,
    channel_id text not null,
    posted_at text not null,
    published integer not null default 0
);
"""


def now() -> str:
    """
    The time in UTC, in the same form as the API's timestamps.
    """
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Store:
    """
    The feeds' state: where they got to, each item waiting to be posted or posted to a feed, and each message sent.
    """

    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.executescript(SCHEMA)

    def get_state(self, key: str) -> str | None:
        """
        A saved value, or None.
        """
        row = self.connection.execute("select value from state where key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_state(self, key: str, value: str) -> None:
        """
        Saves a value.
        """
        with self.connection:
            self.connection.execute(
                "insert into state (key, value) values (?, ?) on conflict (key) do update set value = excluded.value",
                (key, value),
            )

    def add_pending(self, item: dict[str, Any], feeds: list[str]) -> int:
        """
        Queues an item for each feed it hasn't been queued for yet, and returns how many feeds that was.
        """
        item_id = int(item["item"]["id"])
        added_at = (item.get("timestamps") or {}).get("added_at")
        with self.connection:
            cursor = self.connection.executemany(
                "insert or ignore into announcements (item_id, feed, item, added_at) values (?, ?, ?, ?)",
                [(item_id, feed, json.dumps(item), added_at) for feed in feeds],
            )
        return cursor.rowcount

    def pending(self, feed: str) -> list[dict[str, Any]]:
        """
        The items waiting to be posted to a feed, oldest first.
        """
        rows = self.connection.execute(
            "select item from announcements where feed = ? and status = 'pending' order by added_at, item_id",
            (feed,),
        ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def mark(self, feed: str, item_ids: list[int], status: str, message_id: str | None = None) -> None:
        """
        Marks items as posted, with their message, or as failed.
        """
        with self.connection:
            self.connection.executemany(
                "update announcements set status = ?, message_id = ? where feed = ? and item_id = ?",
                [(status, message_id, feed, item_id) for item_id in item_ids],
            )

    def add_message(self, message_id: str, channel_id: str) -> None:
        """
        Records a posted message that still has to be published to the servers following its channel.
        """
        with self.connection:
            self.connection.execute(
                "insert or ignore into messages (message_id, channel_id, posted_at) values (?, ?, ?)",
                (message_id, channel_id, now()),
            )

    def unpublished(self, within: timedelta) -> list[tuple[str, str]]:
        """
        Messages posted within the given time that aren't published yet, as message and channel IDs.
        """
        since = (datetime.now(UTC) - within).isoformat(timespec="seconds").replace("+00:00", "Z")
        return self.connection.execute(
            "select message_id, channel_id from messages where published = 0 and posted_at >= ? order by posted_at",
            (since,),
        ).fetchall()

    def mark_published(self, message_id: str) -> None:
        """
        Marks a message as published, or as not needing it.
        """
        with self.connection:
            self.connection.execute("update messages set published = 1 where message_id = ?", (message_id,))
