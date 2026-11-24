from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.routers import admin, attendance, auth
from app.services.face import initialize_face_models


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_in_threadpool(initialize_face_models)
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Face and location verified attendance management API.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
for api_prefix in ("/api", "/api/v1"):
    app.include_router(auth.router, prefix=api_prefix)
    app.include_router(admin.router, prefix=api_prefix)
    app.include_router(attendance.router, prefix=api_prefix)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
