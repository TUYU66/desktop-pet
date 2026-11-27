"""Count delivered audio for a single play, independently of the seek cursor."""
import asyncio
from datetime import datetime
import sqlite3
import time
from uuid import uuid4

from core.conversation.growth import LOCAL_TIME, LISTEN_SECONDS, record_listen


class ListenProgress:
    def __init__(self):
        self.id = "music:" + uuid4().hex
        self.day = None
        self.microseconds = 0
        self.complete_from_start = True
        self.qualified_at = None
        self.saved = False
        self.retry_after = 0

    def observe(self, samples, rate, now, finished=False):
        if self.qualified_at:
            return
        if self.day is not None and self.day != now.date():
            self.microseconds = 0
            self.complete_from_start = False
        self.day = now.date()
        self.microseconds += round(samples * 1_000_000 / rate)
        if self.microseconds >= LISTEN_SECONDS * 1_000_000 or (finished and self.complete_from_start and self.microseconds > 0):
            self.qualified_at = now

    async def delivered(self, samples, rate, logger, finished=False):
        if self.saved:
            return
        self.observe(samples, rate, datetime.now(LOCAL_TIME), finished)
        if self.qualified_at and time.monotonic() >= self.retry_after:
            try:
                await asyncio.to_thread(record_listen, self.id, self.qualified_at)
                self.saved = True
            except sqlite3.Error:
                self.retry_after = time.monotonic() + 2
                logger.bind(tag=__name__).exception("有效听歌记录暂未写入")
