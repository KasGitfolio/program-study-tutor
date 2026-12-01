"""Run with:  python -m aitutor   (binds to 127.0.0.1 only; the app is meant for local use)."""
import logging
import os

import uvicorn

from .app import create_app


def main() -> None:
    logging.basicConfig(level=os.environ.get("AITUTOR_LOG", "INFO"))
    port = int(os.environ.get("AITUTOR_PORT", "8765"))
    uvicorn.run(create_app(), host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
