"""Entry point: runs the FastAPI webhook and the poller loop together.

Both live in the same process for simplicity. The webhook serves on the
configured port, and the poller wakes every POLL_INTERVAL_SECONDS.
"""
import asyncio
import logging

import uvicorn

from .config import get_settings
from .poller import run_poller_loop
from .webhook import app


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s · %(message)s",
    )


async def main() -> None:
    configure_logging()
    settings = get_settings()

    config = uvicorn.Config(
        app,
        host=settings.webhook_host,
        port=settings.webhook_port,
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)

    tasks = [asyncio.create_task(server.serve(), name="webhook")]

    has_x_credentials = all([
        settings.x_username,
        settings.x_password,
    ]) or bool(settings.x_bearer_token)
    if has_x_credentials:
        tasks.append(asyncio.create_task(run_poller_loop(), name="poller"))
    else:
        logging.info("X poller disabled (no credentials in .env).")

    try:
        await asyncio.gather(*tasks)
    except (KeyboardInterrupt, asyncio.CancelledError):
        logging.info("Shutting down")
        for t in tasks:
            t.cancel()
        await asyncio.sleep(0.5)
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
