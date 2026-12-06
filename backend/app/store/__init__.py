"""Storage backend selection: Postgres when DATABASE_URL is set, otherwise local files."""
import threading

from .base import PageUpdate, Store  # noqa: F401

_STORE = None
_LOCK = threading.Lock()


def get_store() -> Store:
    global _STORE
    if _STORE is None:
        with _LOCK:
            if _STORE is None:
                from .. import config
                if config.DATABASE_URL:
                    from .pg_store import PgStore
                    _STORE = PgStore(config.DATABASE_URL)
                else:
                    from .file_store import FileStore
                    _STORE = FileStore(config.DATA_DIR, seed_yaml=config.SITES_FILE)
    return _STORE


def set_store(store: Store) -> None:
    """Override the store (tests)."""
    global _STORE
    _STORE = store
