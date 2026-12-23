from asyncio import Lock
from collections import OrderedDict

from app.models import SubmissionStatus


class SubmissionStore:
    def __init__(self, limit: int = 1000):
        self._items: OrderedDict[str, SubmissionStatus] = OrderedDict()
        self._lock = Lock()
        self._limit = limit

    async def set(self, item: SubmissionStatus) -> None:
        async with self._lock:
            self._items[item.submission_id] = item
            self._items.move_to_end(item.submission_id)
            while len(self._items) > self._limit:
                self._items.popitem(last=False)

    async def get(self, submission_id: str) -> SubmissionStatus | None:
        async with self._lock:
            return self._items.get(submission_id)
