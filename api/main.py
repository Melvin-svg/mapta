from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

from api.routes.assessments import router as assessments_router  # noqa: E402
from storage.database import init_db  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="MAPTA-Lab API", lifespan=lifespan)
app.include_router(assessments_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
