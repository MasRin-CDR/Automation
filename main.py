from __future__ import annotations

import sys

from app.config.settings import load_settings
from app.database.db_manager import DatabaseManager
from app.ui.main_window import MainWindow
from app.utils.logging_config import configure_logging


def main() -> int:
    settings = load_settings()
    settings.ensure_directories()

    logger = configure_logging(settings)
    logger.info("Starting %s", settings.app_name)

    database = DatabaseManager(settings.database_path, logger)
    database.initialize()

    app = MainWindow(settings=settings, database=database, logger=logger)

    try:
        app.mainloop()
        return 0
    except Exception:
        logger.exception("Fatal application error")
        return 1
    finally:
        app.shutdown_services()
        database.close()
        logger.info("Application shutdown complete")


if __name__ == "__main__":
    raise SystemExit(main())
