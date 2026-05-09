from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import os

from services.song_stats import search_songs

router = APIRouter()
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "..", "templates"))


@router.get("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    q: str = Query(default=""),
    period: str = Query(default="all", regex="^(all|4w|12w|1y)$"),
):
    songs = search_songs(query=q, period=period) if q.strip() else []
    return templates.TemplateResponse(request, "search.html", {
        "songs": songs,
        "query": q,
        "period": period,
    })
