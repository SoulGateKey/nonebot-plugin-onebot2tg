from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from contextlib import closing


class MessageStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS forwarded_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    qq_group_id TEXT NOT NULL,
                    qq_message_id INTEGER NOT NULL,
                    tg_chat_id TEXT NOT NULL,
                    tg_message_id INTEGER NOT NULL,
                    created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                    UNIQUE (
                        qq_group_id,
                        qq_message_id,
                        tg_chat_id,
                        tg_message_id
                    )
                );
                CREATE INDEX IF NOT EXISTS idx_forwarded_messages_qq_message
                ON forwarded_messages (qq_group_id, qq_message_id);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=5)
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @staticmethod
    def _restore_chat_id(value: str) -> str | int:
        return int(value) if value.lstrip("-").isdigit() else value

    async def save(
        self,
        group_id: str | int,
        message_id: int,
        tg_chat_id: str | int,
        tg_message_ids: list[int],
    ) -> None:
        if tg_message_ids:
            await asyncio.to_thread(
                self._save, str(group_id), message_id, str(tg_chat_id), tg_message_ids
            )

    def _save(
        self,
        group_id: str,
        message_id: int,
        tg_chat_id: str,
        tg_message_ids: list[int],
    ) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "DELETE FROM forwarded_messages "
                "WHERE qq_group_id = ? AND qq_message_id = ?",
                (group_id, message_id),
            )
            connection.executemany(
                "INSERT INTO forwarded_messages "
                "(qq_group_id, qq_message_id, tg_chat_id, tg_message_id) "
                "VALUES (?, ?, ?, ?)",
                [
                    (group_id, message_id, tg_chat_id, tg_message_id)
                    for tg_message_id in tg_message_ids
                ],
            )

    async def get(
        self, group_id: str | int, message_id: int
    ) -> list[tuple[str | int, int]]:
        return await asyncio.to_thread(self._get, str(group_id), message_id)

    def _get(self, group_id: str, message_id: int) -> list[tuple[str | int, int]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT tg_chat_id, tg_message_id FROM forwarded_messages "
                "WHERE qq_group_id = ? AND qq_message_id = ? ORDER BY id",
                (group_id, message_id),
            ).fetchall()
        return [
            (self._restore_chat_id(tg_chat_id), tg_message_id)
            for tg_chat_id, tg_message_id in rows
        ]

    async def delete(self, group_id: str | int, message_id: int) -> None:
        await asyncio.to_thread(self._delete, str(group_id), message_id)

    def _delete(self, group_id: str, message_id: int) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "DELETE FROM forwarded_messages "
                "WHERE qq_group_id = ? AND qq_message_id = ?",
                (group_id, message_id),
            )
