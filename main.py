"""MeshSocial — FastAPI entry point, routes, WebSocket."""

import asyncio
import json
import time

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from models import (
    Post, Reaction, Follow, Profile, Seen,
    engine, init_db, EMOJI_SET, upsert_profile,
)
from feed import get_following_feed, get_popular_feed, get_all_feed, get_reaction_counts
import reticulum_layer

app = FastAPI(title="MeshSocial")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# --- WebSocket manager ---

connected_websockets: set[WebSocket] = set()


async def broadcast_to_all(data: dict):
    """Send JSON data to all connected WebSocket clients."""
    message = json.dumps(data)
    stale = set()
    for ws in connected_websockets:
        try:
            await ws.send_text(message)
        except Exception:
            stale.add(ws)
    connected_websockets.difference_update(stale)


# --- Jinja2 filters ---

def relative_time(ts: float) -> str:
    diff = time.time() - ts
    if diff < 60:
        return "just now"
    elif diff < 3600:
        m = int(diff // 60)
        return f"{m}m ago"
    elif diff < 86400:
        h = int(diff // 3600)
        return f"{h}h ago"
    else:
        d = int(diff // 86400)
        return f"{d}d ago"


templates.env.filters["relative_time"] = relative_time
templates.env.globals["emoji_set"] = EMOJI_SET


# --- Lifecycle ---

@app.on_event("startup")
async def startup():
    init_db()
    loop = asyncio.get_event_loop()
    reticulum_layer.start(loop, broadcast_to_all)


# --- WebSocket ---

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connected_websockets.add(ws)
    try:
        while True:
            await ws.receive_text()  # Keep connection alive
    except WebSocketDisconnect:
        connected_websockets.discard(ws)


# --- HTML routes ---

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    with Session(engine) as session:
        posts = get_following_feed(session)
    return templates.TemplateResponse("feed.html", {
        "request": request,
        "posts": posts,
        "tab": "feed",
        "my_address": reticulum_layer.get_address(),
    })


@app.get("/popular", response_class=HTMLResponse)
async def popular(request: Request):
    with Session(engine) as session:
        posts = get_popular_feed(session)
    return templates.TemplateResponse("feed.html", {
        "request": request,
        "posts": posts,
        "tab": "popular",
        "my_address": reticulum_layer.get_address(),
    })


@app.get("/compose", response_class=HTMLResponse)
async def compose(request: Request, reply_to: str = ""):
    return templates.TemplateResponse("compose.html", {
        "request": request,
        "reply_to": reply_to,
        "my_address": reticulum_layer.get_address(),
    })


@app.get("/network", response_class=HTMLResponse)
async def network(request: Request):
    peers = reticulum_layer.get_network_peers()
    # Enrich with profile data and follow status
    with Session(engine) as session:
        followed_keys = {
            f.following_key
            for f in session.exec(select(Follow)).all()
        }
        for peer in peers:
            profile = session.exec(
                select(Profile).where(Profile.node_key == peer["address"])
            ).first()
            if profile:
                peer["display_name"] = profile.display_name
                peer["last_seen"] = profile.last_seen
            else:
                peer["display_name"] = None
                peer["last_seen"] = None
            peer["is_followed"] = peer["address"] in followed_keys
    return templates.TemplateResponse("network.html", {
        "request": request,
        "peers": peers,
        "my_address": reticulum_layer.get_address(),
    })


# --- REST API ---

@app.get("/api/feed")
async def api_feed():
    with Session(engine) as session:
        return get_following_feed(session)


@app.get("/api/popular")
async def api_popular():
    with Session(engine) as session:
        return get_popular_feed(session)


@app.post("/api/post")
async def api_post(content: str = Form(...), post_type: str = Form("post"),
                   reply_to: str = Form("")):
    reply_ref = reply_to if reply_to else None
    lxmf_hash = reticulum_layer.send_post(content, post_type, reply_ref)
    if lxmf_hash:
        return {"status": "ok", "lxmf_hash": lxmf_hash}
    return {"status": "error", "message": "Reticulum not ready"}


@app.post("/api/react")
async def api_react(post_id: str = Form(...), emoji_index: int = Form(...)):
    ok = reticulum_layer.send_reaction(post_id, emoji_index)
    if ok:
        # Return updated counts
        with Session(engine) as session:
            counts = get_reaction_counts(session, post_id)
            reactions = [
                {"emoji": EMOJI_SET[idx], "index": idx, "count": cnt}
                for idx, cnt in sorted(counts.items())
                if idx < len(EMOJI_SET)
            ]
        return {"status": "ok", "reactions": reactions}
    return {"status": "error"}


@app.post("/api/follow")
async def api_follow(key: str = Form(...), display_name: str = Form("")):
    with Session(engine) as session:
        existing = session.exec(
            select(Follow).where(Follow.following_key == key)
        ).first()
        if not existing:
            session.add(Follow(
                following_key=key,
                display_name=display_name or None,
            ))
            session.commit()
    return {"status": "ok"}


@app.delete("/api/follow/{key}")
async def api_unfollow(key: str):
    with Session(engine) as session:
        follow = session.exec(
            select(Follow).where(Follow.following_key == key)
        ).first()
        if follow:
            session.delete(follow)
            session.commit()
    return {"status": "ok"}


@app.get("/api/network")
async def api_network():
    return reticulum_layer.get_network_peers()


# --- HTMX partials ---

@app.post("/htmx/post", response_class=HTMLResponse)
async def htmx_post(request: Request, content: str = Form(...),
                     post_type: str = Form("post"), reply_to: str = Form("")):
    """Handle post submission from compose form, return redirect."""
    reply_ref = reply_to if reply_to else None
    reticulum_layer.send_post(content, post_type, reply_ref)
    return RedirectResponse("/", status_code=303)


@app.post("/htmx/follow", response_class=HTMLResponse)
async def htmx_follow(request: Request, key: str = Form(...),
                       display_name: str = Form("")):
    """Handle follow from network page, return updated button HTML."""
    with Session(engine) as session:
        existing = session.exec(
            select(Follow).where(Follow.following_key == key)
        ).first()
        if not existing:
            session.add(Follow(following_key=key, display_name=display_name or None))
            session.commit()
    return HTMLResponse(f'''<form hx-post="/htmx/unfollow" hx-target="#follow-{key[:12]}" hx-swap="innerHTML" class="inline">
    <input type="hidden" name="key" value="{key}">
    <button type="submit"
        class="text-xs bg-slate-700 hover:bg-slate-600 text-red-400 px-3 py-1 rounded transition">
        Unfollow
    </button>
</form>''')


@app.post("/htmx/unfollow", response_class=HTMLResponse)
async def htmx_unfollow(request: Request, key: str = Form(...)):
    """Handle unfollow from network page, return updated button HTML."""
    with Session(engine) as session:
        follow = session.exec(
            select(Follow).where(Follow.following_key == key)
        ).first()
        if follow:
            session.delete(follow)
            session.commit()
    return HTMLResponse(f'''<form hx-post="/htmx/follow" hx-target="#follow-{key[:12]}" hx-swap="innerHTML" class="inline">
    <input type="hidden" name="key" value="{key}">
    <input type="hidden" name="display_name" value="">
    <button type="submit"
        class="text-xs bg-slate-700 hover:bg-slate-600 text-emerald-400 px-3 py-1 rounded transition">
        Follow
    </button>
</form>''')


@app.post("/htmx/react", response_class=HTMLResponse)
async def htmx_react(request: Request, post_id: str = Form(...),
                      emoji_index: int = Form(...)):
    """Handle reaction click, return updated reaction bar HTML."""
    reticulum_layer.send_reaction(post_id, emoji_index)
    with Session(engine) as session:
        counts = get_reaction_counts(session, post_id)
        reactions = [
            {"emoji": EMOJI_SET[idx], "index": idx, "count": cnt}
            for idx, cnt in sorted(counts.items())
            if idx < len(EMOJI_SET)
        ]
    return templates.TemplateResponse("_reactions.html", {
        "request": request,
        "post_hash": post_id,
        "reactions": reactions,
    })
