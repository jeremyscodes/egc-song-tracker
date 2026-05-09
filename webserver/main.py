"""EGC Song Tracker — Web Server (FastAPI)."""

import os
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv

load_dotenv()

from routers import stats, search

app = FastAPI(title="EGC Song Tracker")

app.include_router(stats.router)
app.include_router(search.router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), reload=True)
