"""Register routes using the existing FastAPI app, credentials and lock."""
import logging
import time
from pathlib import Path
from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import Literal
from pure_random import spotify_request, get_current_user, get_saved_tracks, replace_playlist_tracks
from music_game import MusicGame, parse_songs

class GameInput(BaseModel):
    seed: str
    songs: str
    words: list[str]
    family: bool = True
    validate_seed: bool = True
    mode: Literal["hybrid", "auto", "manual", "strict"] = "hybrid"

class ResolveInput(BaseModel):
    session_id: str
    selections: dict[str, str]


def register_music_game(app, authenticate, generation_lock):
    # In-memory cache: no credentials or library data written to disk.
    cache = {'tracks': None, 'time': 0, 'user': None}
    def library():
        user = get_current_user()['id']
        if cache['tracks'] is None or cache['user'] != user or time.monotonic()-cache['time'] > 86400:
            tracks = get_saved_tracks()
            cache.update(tracks=tracks, time=time.monotonic(), user=user)
        return cache['tracks']
    game = MusicGame(spotify_request, get_current_user, library, replace_playlist_tracks)

    def locked(fn):
        if not generation_lock.acquire(blocking=False):
            raise HTTPException(409, 'Ya hay una operación en curso.')
        try:
            return fn()
        except ValueError as e:
            logging.warning("Music Game validation: %s", e)
            raise HTTPException(422, str(e)) from e
        except Exception as e:
            logging.exception('Music Game operation failed')
            raise HTTPException(502, 'Error de Spotify. Revisa la consola del servidor.') from e
        finally:
            generation_lock.release()

    @app.post('/api/v1/playlists/music-game')
    def generate(data: GameInput, authenticated=Depends(authenticate)):
        return locked(lambda: game.generate(data.seed.strip(), parse_songs(data.songs), [w.strip() for w in data.words], data.family, data.validate_seed, data.mode))

    @app.post('/api/v1/music-game/resolve')
    def resolve(data: ResolveInput, authenticated=Depends(authenticate)):
        return locked(lambda: game.confirm(data.session_id, data.selections))

    @app.get('/api/v1/music-game/previous')
    def previous(authenticated=Depends(authenticate)):
        def run():
            _, tracks = game.previous()
            return {'songs': [t['name']+' — '+', '.join(a['name'] for a in t['artists']) for t in tracks]}
        return locked(run)

    @app.post('/api/v1/music-game/refresh')
    def refresh(authenticated=Depends(authenticate)):
        def run():
            cache['time'] = float('-inf')
            return {'library_size':len(library())}
        return locked(run)

    @app.get('/ui', response_class=HTMLResponse)
    def ui(authenticated=Depends(authenticate)):
        return HTMLResponse(Path(__file__).with_name('music_game.html').read_text(encoding='utf-8'), headers={'Cache-Control':'no-store'})
