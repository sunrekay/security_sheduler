"""Entrypoint shifts-api: uvicorn с TLS-параметрами из единого tls-модуля."""

from __future__ import annotations

import uvicorn

from sched_services.config import TlsConfig, load_settings
from sched_services.tls import uvicorn_ssl_kwargs
from src.app import create_app

app = create_app()

if __name__ == "__main__":
    tls = load_settings(TlsConfig).to_settings()
    uvicorn.run(app, host="0.0.0.0", port=8000, **uvicorn_ssl_kwargs(tls))
