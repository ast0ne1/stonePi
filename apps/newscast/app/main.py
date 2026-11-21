import logging
from contextlib import asynccontextmanager

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from stonepi_auth.brand import mount_brand_fonts
from fastapi.staticfiles import StaticFiles

from app.auth import install_csrf_handler
from app.db import SessionLocal, init_db
from app.routers import agent, feeds, opds, stories, ui, x3, xteink
from app.config import BACKUPS_DIR, BRIEFING_DIR, DATA_DIR, FAVICON_DIR, LIBRARY_DIR, PACKAGES_DIR, ROOT_DIR, UPDATES_DIR, env
from app.services.catalog import seed_recommended_feeds
from app.services.categories import seed_builtin_categories
from app.services.favicon import capture_missing_feeds, seed_bundled_favicons
from app.services import briefing, reader_push
from app.services.ingest import run_ingest

SCHEDULER_TICK_MINUTES = 5
# /favicons holds icons fetched from feed hosts and is served unauthenticated on the
# shared platform origin. Lock it down so a hostile image can never run script here.
FAVICON_CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"


class FaviconFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Content-Security-Policy"] = FAVICON_CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


logging.basicConfig(level=logging.INFO)
# The reader push ticks every few seconds on its own executor, whose per-run INFO lines
# are muted so the journal still shows the refresh job clearly.
scheduler = BackgroundScheduler(executors={"default": ThreadPoolExecutor(10), "reader": ThreadPoolExecutor(2)})
logging.getLogger("apscheduler.executors.reader").setLevel(logging.WARNING)


def _scheduled_ingest() -> None:
    db = SessionLocal()
    try:
        run_ingest(db, force=False)
        briefing.maybe_publish_daily_briefing(db)
    finally:
        db.close()


def _scheduled_reader_push() -> None:
    # Its own job so the queue goes out while the reader is awake, not only after a
    # (sometimes minutes-long) refresh finishes; the paper published above is picked up here.
    db = SessionLocal()
    try:
        reader_push.auto_push(db)
    except Exception:  # noqa: BLE001
        logging.getLogger("newscast").exception("background reader push failed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BRIEFING_DIR.mkdir(parents=True, exist_ok=True)
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    FAVICON_DIR.mkdir(parents=True, exist_ok=True)
    PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    seed_bundled_favicons()
    init_db()
    db = SessionLocal()
    try:
        seed_builtin_categories(db)
        seed_recommended_feeds(db)
        # One-off: strip page furniture ("Advertisement", "Loading", …) from stored stories.
        try:
            from app.services.text_cleanup import run_tidy_once

            run_tidy_once(db)
        except Exception:  # noqa: BLE001
            logging.getLogger("newscast").exception("stored-story tidy-up failed")
        # One-off: hidden-element extraction fix (ABC score rail); empties the article cache.
        try:
            from app.services.text_cleanup import repair_extracts_once

            repaired = repair_extracts_once(db)
            if repaired:
                logging.getLogger("newscast").info("removed score rails from %s stored stories", repaired)
        except Exception:  # noqa: BLE001
            logging.getLogger("newscast").exception("article extract repair failed")
    finally:
        db.close()
    capture_missing_feeds()
    scheduler.add_job(
        _scheduled_ingest,
        "interval",
        minutes=SCHEDULER_TICK_MINUTES,
        id="ingest",
        replace_existing=True,
    )
    scheduler.add_job(
        _scheduled_reader_push,
        "interval",
        seconds=reader_push.AUTO_PUSH_SECONDS,
        executor="reader",
        id="reader_push",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="NewsCast", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
if env.stonepi_prefix:
    from stonepi_auth.prefix import PrefixMiddleware

    app.add_middleware(PrefixMiddleware, prefix=env.stonepi_prefix)

install_csrf_handler(app)
app.mount("/static", StaticFiles(directory=str(ROOT_DIR / "app" / "static")), name="static")
mount_brand_fonts(app)  # /assets/fonts when reached directly (run-dev); nginx serves it on the Pi
app.mount("/favicons", FaviconFiles(directory=str(FAVICON_DIR)), name="favicons")
app.include_router(agent.router)
app.include_router(ui.public)
app.include_router(ui.router)
app.include_router(feeds.router)
app.include_router(stories.router)
app.include_router(x3.router)
app.include_router(opds.router)
app.include_router(xteink.router)
