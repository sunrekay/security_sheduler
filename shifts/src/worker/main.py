"""Entrypoint shifts-worker."""

from __future__ import annotations

import asyncio
import contextlib
import signal

from src.composition import AppContainer
from src.worker.processor import OutboxProcessor


async def main() -> None:
    container = await AppContainer.build()
    container.start_monitors()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    try:
        await OutboxProcessor(container).run(stop)
    finally:
        await container.aclose()


if __name__ == "__main__":
    asyncio.run(main())
