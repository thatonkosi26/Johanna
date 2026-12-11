"""Run the persistent Johanna backend application."""

from __future__ import annotations

import argparse
import logging
import signal
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from johanna.backend import integration_settings
from johanna.backend.application import JohannaApplication
from johanna.backend.server import REPOSITORY, build_auth_service, build_wsgi_app
from johanna.infrastructure.config import AppConfig, ConfigurationError
from johanna.infrastructure.instance_lock import InstanceLockError
from johanna.infrastructure.logging_config import configure_logging

ACCESS_LOGGER = logging.getLogger("johanna.access")


class ExclusiveWSGIServer(ThreadingMixIn, WSGIServer):
    """Threaded (a slow MT5 request never blocks other requests) and refuses to share a
    port: without ``allow_reuse_address = False`` Windows lets a second backend bind it.

    ``request_queue_size`` is the listen backlog. The ``socketserver`` default of 5 is too
    small for the dashboard: the browser opens parallel connections for its ES modules
    (25 plus ``app.js``) and live polls, and Windows *refuses* (rather than delays) connections
    beyond a full backlog, so one refused module leaves the page unrendered (P6.2b.9)."""

    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 64


class LoggingRequestHandler(WSGIRequestHandler):
    """Send access lines through structured logging instead of raw stderr."""

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib signature
        ACCESS_LOGGER.info(
            "%s %s",
            self.address_string(),
            format % args,
        )


def announce_setup(auth, config: AppConfig) -> None:
    """First run: print the one-time setup code to this console only (never logged, never
    served over HTTP). Whoever creates the first administrator must be able to see it."""
    code = auth.setup_code()
    if code:
        print(
            "\n  Johanna first-run setup: no administrator exists yet.\n"
            f"  Open http://{config.server.host}:{config.server.port}/#setup and enter the "
            f"one-time setup code:  {code}\n",
            flush=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Johanna backend")
    parser.add_argument("--config", help="TOML configuration file (defaults to built-in settings)")
    args = parser.parse_args(argv)
    try:
        config = AppConfig.load(args.config)
        auth = build_auth_service(config)
        # Switches saved in the app (Settings, administrators) override the file's integrations.
        saved = integration_settings.IntegrationSettings(
            integration_settings.settings_path(auth.store.path)
        ).load()
        config = integration_settings.apply(config, saved, base_dir=REPOSITORY)
        application = JohannaApplication(config)
    except ConfigurationError as exc:
        print(f"Johanna configuration error: {exc}")
        return 2
    configure_logging(config.log_level)
    logger = logging.getLogger("johanna")
    previous_term = None

    def request_shutdown(signum, frame) -> None:
        del signum, frame
        raise KeyboardInterrupt

    # Bind first: if the port is taken, no lock is acquired and no worker starts.
    try:
        server = make_server(
            config.server.host,
            config.server.port,
            build_wsgi_app(application, auth),
            server_class=ExclusiveWSGIServer,
            handler_class=LoggingRequestHandler,
        )
    except OSError as exc:
        logger.error(
            "Johanna backend could not bind its address: %s",
            exc,
            extra={"host": config.server.host, "port": config.server.port},
        )
        return 1
    try:
        if hasattr(signal, "SIGTERM"):
            previous_term = signal.signal(signal.SIGTERM, request_shutdown)
        with server:
            application.start()
            logger.info(
                "Johanna backend started",
                extra={"host": config.server.host, "port": config.server.port},
            )
            announce_setup(auth, config)
            server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
    except InstanceLockError as exc:
        logger.error("Johanna backend not started: %s", exc)
        return 1
    except Exception:
        logger.exception("Johanna backend failed")
        return 1
    finally:
        if previous_term is not None:
            signal.signal(signal.SIGTERM, previous_term)
        application.stop()
        logger.info("Johanna backend stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
