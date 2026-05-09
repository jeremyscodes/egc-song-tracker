from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import os

from services.song_stats import get_song_stats, get_songs_by_key

router = APIRouter()
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "..", "templates"))


@router.get("/", response_class=HTMLResponse)
async def index(
    request: Request,
    period: str = Query(default="all", regex="^(all|4w|12w|1y)$"),
    sort: str = Query(default="plays", regex="^(plays|title|key)$"),
):
    songs = get_song_stats(period=period, sort=sort)
    return templates.TemplateResponse(request, "index.html", {
        "songs": songs,
        "period": period,
        "sort": sort,
        "total_songs": len(songs),
    })


@router.get("/by-key", response_class=HTMLResponse)
async def by_key(
    request: Request,
    period: str = Query(default="all", regex="^(all|4w|12w|1y)$"),
):
    groups = get_songs_by_key(period=period)
    return templates.TemplateResponse(request, "by_key.html", {
        "groups": groups,
        "period": period,
    })
