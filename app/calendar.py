"""Async production-calendar adapter with retries and a weekday fallback."""

import asyncio
import random
from datetime import date

import httpx


class Calendar:
    """One HTTP client and response cache for the lifetime of the app."""

    def __init__(
        self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            timeout=httpx.Timeout(connect=0.4, read=0.6, write=0.4, pool=0.4),
            transport=transport,
            trust_env=False,
        )
        self._cache: dict[date, bool] = {}
        self._pending: dict[date, asyncio.Task[tuple[bool, bool]]] = {}

    async def close(self) -> None:
        pending = list(self._pending.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self._client.aclose()

    async def is_workday(self, day: date) -> tuple[bool, bool]:
        """Return (is a workday, official calendar data could not be obtained)."""
        if day in self._cache:
            return self._cache[day], False
        task = self._pending.get(day)
        if task is None:
            task = asyncio.create_task(self._load(day))
            self._pending[day] = task
        # Cancellation of one HTTP request must not cancel the shared lookup.
        return await asyncio.shield(task)

    async def _load(self, day: date) -> tuple[bool, bool]:
        try:
            for attempt in range(3):
                try:
                    response = await self._client.get(day.strftime("%Y%m%d"))
                except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                    retry = True
                except httpx.RequestError:
                    break
                else:
                    if response.status_code == 200 and (
                        result := response.text.strip()
                    ) in {"0", "1"}:
                        workday = result == "0"
                        self._cache[day] = workday
                        return workday, False
                    retry = response.is_server_error

                if not retry or attempt == 2:
                    break
                await asyncio.sleep(0.08 * 2**attempt + random.uniform(0, 0.035))

            return day.weekday() < 5, True
        finally:
            self._pending.pop(day, None)
