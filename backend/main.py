import logging
import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from api import auth
from api import admin
from api import issues
from api import ldc
from api import pan
from api import tracked_issues
from api import ledger
from api import corrections
from api import reports
from api import sap_data
from api import upload_rows
from api import notifications

from services.ledger_totals import rebuild_pending

load_dotenv()
logger = logging.getLogger(__name__)


def _origin(url: str) -> str | None:
    """'https://tds.example.com/app/' -> 'https://tds.example.com' (what a browser sends as Origin)."""
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


def _allowed_origins() -> list[str]:
    """Local development addresses, the frontend address (FRONTEND_URL, also
    used for invite / reset links) and any extra ones in CORS_ORIGINS
    (comma-separated), e.g. a second UAT address."""
    origins = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://192.168.10.178:5173",
    ]
    configured = [os.getenv("FRONTEND_URL", ""), *os.getenv("CORS_ORIGINS", "").split(",")]
    for origin in filter(None, map(_origin, configured)):
        if origin not in origins:
            origins.append(origin)
    return origins


if not os.getenv("FRONTEND_URL"):
    logger.warning(
        "FRONTEND_URL is not set: invite and password-reset links will point to "
        "http://localhost:5173 and only local frontends can call the API."
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    # First start after an update, or after a run was cut off: work out the
    # stored totals that are missing. In the background, so login is not held up.
    threading.Thread(target=rebuild_pending, name="stored-totals", daemon=True).start()
    yield


app = FastAPI(title="TDS Issue Detection System", lifespan=lifespan)

# Upload results run to tens of MB of repetitive JSON; gzip cuts the download
# roughly tenfold and the browser decompresses it transparently. Level 5
# keeps compression time low compared with the default of 9.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}):5173$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(issues.router)
app.include_router(ldc.router)
app.include_router(pan.router)
app.include_router(tracked_issues.router)
app.include_router(ledger.router)
app.include_router(corrections.router)
app.include_router(reports.router)
app.include_router(sap_data.router)
app.include_router(upload_rows.router)
app.include_router(notifications.router)


@app.get("/")
def root():
    return {"message": "TDS Issue Detection System API is running"}


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "TDS Issue Detection System API",
        "version": "1.0.0"
    }
