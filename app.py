
import os
import secrets
import threading
from pathlib import Path
from fastapi import Header
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from dotenv import load_dotenv

from pure_random import (
    get_current_user,
    get_saved_tracks,
    generate_random_selection,
    create_or_update_playlist
)

load_dotenv()

app = FastAPI(
    title="Pure Random API",
    version="2.0.0"
)

BASE_DIR = Path(__file__).resolve().parent

app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static"
)

security = HTTPBasic()
generation_lock = threading.Lock()


def authenticate(
    credentials: HTTPBasicCredentials = Depends(security)
):
    username = os.environ["PURE_RANDOM_USER"]
    password = os.environ["PURE_RANDOM_PASSWORD"]

    valid_user = secrets.compare_digest(
        credentials.username.encode(),
        username.encode()
    )

    valid_password = secrets.compare_digest(
        credentials.password.encode(),
        password.encode()
    )

    if not (valid_user and valid_password):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"}
        )

@app.get("/")
def home(authenticated=Depends(authenticate)):

    return FileResponse(
        BASE_DIR / "static" / "index.html"
    )


@app.get("/health")
def health():

    return {
        "application": "Pure Random",
        "version": "2.1.0",
        "status": "online"
    }

@app.post("/api/v1/playlists/random")
def generate_playlist(
    authenticated=Depends(authenticate),
    x_pure_random_request: str = Header(default="")
):
    if x_pure_random_request != "1":
        raise HTTPException(
            status_code=403,
            detail="Missing required request header"
        )
    
    if not generation_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="A playlist is already being generated"
        )

    try:
        user = get_current_user()

        library = get_saved_tracks()

        selection = generate_random_selection(library)

        playlist, action, saved = create_or_update_playlist(
            selection,
            user["id"]
        )

        return {
            "status": "success",
            "action": action,
            "playlist_name": "Pure Random",
            "library_size": len(library),
            "selected_tracks": len(selection),
            "saved_to_library": saved,
            "playlist_id": playlist["id"],
            "playlist_url": (
                "https://open.spotify.com/playlist/"
                + playlist["id"]
            )
        }

    except Exception:
        import logging
        logging.exception("Playlist generation failed")

        raise HTTPException(
            status_code=502,
            detail="Playlist generation failed. Check server logs."
        )

    finally:
        generation_lock.release()

from music_game_api import register_music_game

register_music_game(
    app,
    authenticate,
    generation_lock
)
