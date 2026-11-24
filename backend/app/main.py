from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .cron_auth import cron_auth_status
from .draw_history import HistoryUnavailable
from .scheduler import shutdown_scheduler, start_scheduler
from .service import (
    check_prediction_results,
    generate_weekly_prediction,
    load_verified_draw,
    run_weekly_maintenance,
    sync_draws,
)
from .store import fetch_predictions


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()


app = FastAPI(title="Lotto Play Picker API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://lotto-play-picker.vercel.app", "https://lotto.42222.cloud"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def require_cron_secret(authorization: str | None) -> None:
    status = cron_auth_status(authorization, settings.cron_secret)
    if status != 200:
        message = "Cron authentication is not configured." if status == 503 else "Unauthorized"
        raise HTTPException(status_code=status, detail=message)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/predictions")
def predictions():
    try:
        return {"predictions": fetch_predictions()}
    except Exception as exc:
        return {"predictions": [], "error": str(exc)}


@app.post("/api/sync-draws")
def sync_draws_route(authorization: str | None = Header(default=None)):
    try:
        require_cron_secret(authorization)
        return {"ok": True, **sync_draws()}
    except HTTPException:
        raise
    except HistoryUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/generate-weekly")
def generate_weekly_route(authorization: str | None = Header(default=None)):
    try:
        require_cron_secret(authorization)
        return {"ok": True, "prediction": generate_weekly_prediction()}
    except HTTPException:
        raise
    except HistoryUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/check-result")
def check_result_route(authorization: str | None = Header(default=None)):
    try:
        require_cron_secret(authorization)
        return {"ok": True, "checked": check_prediction_results()}
    except HTTPException:
        raise
    except HistoryUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/run-weekly-maintenance")
def run_weekly_maintenance_route(authorization: str | None = Header(default=None)):
    try:
        require_cron_secret(authorization)
        return {"ok": True, **run_weekly_maintenance()}
    except HTTPException:
        raise
    except HistoryUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/draws/{draw_no}")
def draw_route(draw_no: int, with_prizes: bool = False, authorization: str | None = Header(default=None)):
    require_cron_secret(authorization)
    draw = load_verified_draw(draw_no, with_prizes=with_prizes)
    if not draw:
        raise HTTPException(status_code=503, detail="Official lotto draw data is unavailable.")
    return {"draw": draw}
