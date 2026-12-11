import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.logging import new_correlation_id, reset_context, setup_logging
from app.core.exceptions import (
    ConflictError,
    ComfyUIConnectionError,
    ComfyUIResponseError,
    ComfyUITimeoutError,
    ComfyUIWorkflowError,
    LLMConnectionError,
    LLMResponseError,
    LLMTimeoutError,
    NarrativeStateError,
    NotFoundError,
)
from app.routes.chapters import chapters_router, router as seasons_chapters_router
from app.routes.characters import router as catalog_router
from app.routes.scenes import beats_router, scenes_router
from app.routes.seasons import router as series_seasons_router, seasons_router
from app.routes.series import router as series_router
from app.routes.shots import beats_router as shot_beats_router, generations_router, shots_router

setup_logging()

app = FastAPI()

http_logger = logging.getLogger("app.http")


@app.middleware("http")
async def http_correlation(request: Request, call_next):
    cid = new_correlation_id()
    start = time.perf_counter()
    response = await call_next(request)
    http_logger.log(
        logging.DEBUG,
        "http.access",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - start) * 1000),
            "correlation_id": cid,
        },
    )
    response.headers["X-Correlation-ID"] = cid
    reset_context()
    return response


@app.get("/")
async def home():
    return {"msg": "APP funcionando"}


app.include_router(series_router)
app.include_router(seasons_router)
app.include_router(series_seasons_router)
app.include_router(seasons_chapters_router)
app.include_router(chapters_router)
app.include_router(catalog_router)
app.include_router(scenes_router)
app.include_router(beats_router)
app.include_router(shot_beats_router)
app.include_router(shots_router)
app.include_router(generations_router)


@app.exception_handler(NotFoundError)
async def not_found_error_handler(request: Request, exc: NotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(LLMConnectionError)
async def llm_connection_error_handler(request: Request, exc: LLMConnectionError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(LLMTimeoutError)
async def llm_timeout_error_handler(request: Request, exc: LLMTimeoutError):
    return JSONResponse(status_code=504, content={"detail": str(exc)})


@app.exception_handler(LLMResponseError)
async def llm_response_error_handler(request: Request, exc: LLMResponseError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_error_handler(request: Request, exc: ConflictError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(NarrativeStateError)
async def narrative_state_error_handler(request: Request, exc: NarrativeStateError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(ComfyUIConnectionError)
async def comfy_connection_error_handler(request: Request, exc: ComfyUIConnectionError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(ComfyUITimeoutError)
async def comfy_timeout_error_handler(request: Request, exc: ComfyUITimeoutError):
    return JSONResponse(status_code=504, content={"detail": str(exc)})


@app.exception_handler(ComfyUIResponseError)
async def comfy_response_error_handler(request: Request, exc: ComfyUIResponseError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(ComfyUIWorkflowError)
async def comfy_workflow_error_handler(request: Request, exc: ComfyUIWorkflowError):
    return JSONResponse(status_code=500, content={"detail": str(exc)})
