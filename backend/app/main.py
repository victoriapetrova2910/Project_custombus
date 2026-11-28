
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.rides import router as rides_router
from app.api.dispatcher import router as dispatcher_router
from app.api.preorders import router as preorders_router
from app.api.preorders import my_router

from app.api.payments import router as payments_router

from app.api.stops import router as stops_router
from app.api.trips import router as trips_router
from app.api.trips import search_router

app = FastAPI(
    title="По пути",
    description="Сервис предварительного бронирования поездок",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if origin.strip()
    ],
    allow_origin_regex=r"http://(?:localhost|127\.0\.0\.1):(?:5173|4173)",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

app.include_router(auth_router)
app.include_router(rides_router)
app.include_router(preorders_router)
app.include_router(my_router)
app.include_router(payments_router)
app.include_router(trips_router)
app.include_router(search_router)
app.include_router(stops_router)
app.include_router(dispatcher_router)

@app.get("/")
def root():
    return {"message": "Сервис «По пути» работает!"}


@app.get("/health")
def health_check():
    return {"status": "ok"}
