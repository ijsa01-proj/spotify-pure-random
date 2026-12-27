"""Music Game: resolve 50 tracks + 5 word tracks before touching a playlist."""
import random
import time
import uuid
import re
import unicodedata
from collections import Counter

NAME = 'Music Game'
rng = random.SystemRandom()


def normalize(value):
    value = unicodedata.normalize('NFKD', value.casefold())
    return ''.join(c for c in value if not unicodedata.combining(c))


def clean(value):
    return ' '.join(re.findall(r'[^\W_]+', normalize(value)))


def base_title(value):
    return clean(re.sub(r'\s*[-–—(\[]\s*(?:\d{4}\s+)?remaster(?:ed)?\b.*$', '', value, flags=re.I))


# Explicit title variants; artist matching is still required.
TITLE_ALIASES = [
    ('Un millón de amigos', '1 millón de amigos'),
    ('I Feel Good (I Got You)', 'I Got You (I Feel Good)'),
    ('3 Little Birds', 'Three Little Birds'),
    ('I Can Go the Distance', 'Go the Distance'),
    ('I Knew You Were Waiting (For Me)', 'I Knew You Were Waiting'),
    ('Y cómo quieres que te quiera', 'Cómo quieres que te quiera'),
]


def title_forms(title):
    base = base_title(title)
    for group in TITLE_ALIASES:
        forms = {base_title(t) for t in group}
        if base in forms:
            return forms
    return {base}


def artist_matches(expected, artists):
    names = [clean(a['name']) for a in artists]
    if clean(expected) in names or clean(expected) == ' '.join(names):
        return True
    parts = [clean(x) for x in re.split(r'\s+(?:&|and|y|feat\.?|ft\.?)\s+|,\s*', expected, flags=re.I)]
    return len(parts) > 1 and all(x in names for x in parts)


def chars(value):
    return Counter(c for c in normalize(value) if c.isalnum())


def valid_title(title, seed):
    a, b = chars(title), chars(seed)
    return bool(a) and (sum((a & b).values()) >= 4 or not (a-b))


def key(track):
    artists = track.get('artists') or []
    return base_title(track['name']), clean(artists[0]['name']) if artists else ''


def identities(track):
    result = {('title_artist', *key(track)), ('uri', track['uri'])}
    isrc = (track.get('external_ids') or {}).get('isrc')
    if isrc:
        result.add(('isrc', isrc))
    linked = (track.get('linked_from') or {}).get('uri')
    if linked:
        result.add(('uri', linked))
    return result


def usable(track):
    return bool(track and track.get('uri', '').startswith('spotify:track:')
                and not track.get('is_local') and track.get('is_playable') is not False
                and track.get('name') and track.get('artists'))


def contains_word(title, word):
    return bool(re.search(r'\b'+re.escape(normalize(word))+r'\b', normalize(title)))


def word_search_terms(word):
    """Try the full word, then progressively shorter prefixes."""
    word = normalize(word).strip()
    return [word[:length] for length in range(len(word), 0, -1)]


def matches_word_search(track, term):
    """Approximate saved-library search using titles and credited artists."""
    return term in normalize(track['name']) or any(
        term in normalize(artist['name']) for artist in track['artists']
    )


def build_playlist_order(main, words):
    if len(main) != 50 or len(words) != 5:
        raise ValueError('Se requieren 50 canciones y 5 palabras resueltas.')
    return [track for i in range(5) for track in (*main[i*10:(i+1)*10], words[i])]


def parse_songs(text):
    result = []
    for line in text.splitlines():
        line = re.sub(r'^\s*(?:\d+[.)]\s*|[-*]\s+)', '', line.strip()).strip()
        if not line:
            continue
        parts = re.split(r'\s+[—–-]\s+', line, maxsplit=1)
        if len(parts) != 2 or not all(p.strip() for p in parts):
            raise ValueError('Formato inválido (Canción — Artista): '+line)
        result.append(dict(title=parts[0].strip(), artist=parts[1].strip()))
    return result


class MusicGame:
    def __init__(self, request, get_user, get_library, replace):
        self.request, self.get_user, self.get_library, self.replace = request, get_user, get_library, replace

    def pages(self, endpoint):
        while endpoint:
            page = self.request('GET', endpoint)
            yield from page['items']
            endpoint = page.get('next')

    def previous(self):
        user = self.get_user()['id']
        matches = [p for p in self.pages('/me/playlists?limit=50') if p and p.get('name') == NAME and p.get('owner', {}).get('id') == user]
        if len(matches) > 1:
            raise ValueError('Hay varias playlists propias Music Game; conserva una sola con ese nombre.')
        playlist = matches[0] if matches else None
        tracks = []
        if playlist:
            for item in self.pages(f"/playlists/{playlist['id']}/items?limit=50"):
                track = item.get('item') or item.get('track')
                if usable(track):
                    tracks.append(track)
        return playlist, tracks

    def search(self, query):
        return self.request('GET', '/search', params={'q':query, 'type':'track', 'limit':10})['tracks']['items']

    def resolve(self, song, excluded, family, mode="hybrid"):
        title, artist = song['title'], song['artist']
        forms = title_forms(title)
        safe_title, safe_artist = title.replace('"',''), artist.replace('"','')
        queries = [f'track:"{safe_title}" artist:"{safe_artist}"', f'{safe_title} {safe_artist}']
        first_artist = re.split(r'\s+&\s+|,\s*', safe_artist)[0]
        for variant in sorted(forms):
            queries.extend([f'track:"{variant}" artist:"{first_artist}"', f'{variant} {first_artist}'])
        queries.append(f'track:"{safe_title}"')
        candidates = {}
        self.last_candidates = {}
        self.last_search_diagnostics = []
        for query in dict.fromkeys(queries):
            for t in self.search(query):
                if not usable(t):
                    continue
                title_ok = base_title(t['name']) in forms
                artist_ok = artist_matches(artist, t['artists'])
                reasons = []
                if not title_ok: reasons.append('title_mismatch')
                if not artist_ok: reasons.append('artist_mismatch')
                if identities(t) & excluded: reasons.append('duplicate_or_previous')
                if family and t.get('explicit'): reasons.append('explicit')
                if not reasons:
                    return t
                # Only matching artists and a complete title before a subtitle are high confidence.
                plain = base_title(re.split(r'\s*\(|\s+[-–—]\s+', t['name'], maxsplit=1)[0])
                high = artist_ok and plain in forms and not re.search(r'\b(live|en vivo|remix|karaoke|instrumental|acoustic|acustico)\b', clean(t['name']))
                blocked = bool(identities(t) & excluded or (family and t.get('explicit')))
                if not blocked and (title_ok or artist_ok):
                    self.last_candidates[t['uri']] = (t, high)

                if title_ok or artist_ok:
                    candidates[t['uri']] = {'title':t['name'], 'artist':', '.join(a['name'] for a in t['artists']), 'reasons':reasons, 'uri':t['uri'], 'recommended':high and not blocked, 'selectable':not blocked}
        self.last_search_diagnostics = list(candidates.values())[:10]
        preferred = [t for t, high in self.last_candidates.values() if high]
        if preferred and mode in ('hybrid', 'auto'):
            return rng.choice(preferred)
        return None

    def generate(self, seed, songs, words, family=True, validate_seed=True, mode="hybrid"):
        self.session = None
        if not re.fullmatch(r'[A-Za-z0-9]{15}', seed):
            raise ValueError('Seed: exactamente 15 caracteres alfanuméricos.')
        if len(songs) != 50 or len(words) != 5 or len({clean(w) for w in words}) != 5:
            raise ValueError('Introduce 50 canciones y 5 palabras diferentes.')
        if any(not re.fullmatch(r'[^\W\d_]{3,6}', w, flags=re.UNICODE) for w in words):
            raise ValueError('Cada palabra debe tener entre 3 y 6 letras.')
        if validate_seed:
            invalid = [s['title'] for s in songs if not valid_title(s['title'], seed)] + [w for w in words if chars(w)-chars(seed)]
            if invalid:
                raise ValueError('No cumplen el seed: '+', '.join(invalid))
        playlist, previous = self.previous()
        excluded = set().union(*(identities(t) for t in previous))
        main, missing = [], []
        pending = {}
        diagnostics = {}
        for index, song in enumerate(songs):
            t = self.resolve(song, excluded, family, mode)
            if t is None:
                missing.append(f"{song['title']} — {song['artist']}")
                diagnostics[missing[-1]] = self.last_search_diagnostics
                pending[index] = dict(self.last_candidates)
                main.append(None)
            else:
                main.append(t)
                excluded.update(identities(t))
        if missing:
            token = uuid.uuid4().hex
            self.session = dict(token=token, expires=time.monotonic()+1800, main=main, pending=pending, words=words, family=family, previous_ids=set().union(*(identities(t) for t in previous)), playlist_id=playlist['id'] if playlist else None)
            return {'status':'incomplete', 'missing_songs':missing, 'matched_songs':50-len(missing), 'playlist_changed':False, 'search_diagnostics':diagnostics, 'session_id':token, 'pending':[{'index':i, 'requested':songs[i]['title']+' — '+songs[i]['artist'], 'candidates':[{'uri':uri,'title':t['name'],'artist':', '.join(a['name'] for a in t['artists']),'recommended':high} for uri,(t,high) in choices.items()]} for i,choices in pending.items()]}
        self.session = None
        return self.finish(playlist, main, words, family, excluded)

    def confirm(self, token, selections):
        session = getattr(self, 'session', None)
        if not session or session['token'] != token or time.monotonic() > session['expires']:
            raise ValueError('Sesión vencida o inválida. Genera nuevamente.')
        if set(selections) != {str(i) for i in session['pending']}:
            raise ValueError('Selecciona todas las canciones pendientes.')
        playlist, previous = self.previous()
        excluded = set().union(*(identities(t) for t in previous))
        if excluded != session['previous_ids'] or (playlist['id'] if playlist else None) != session['playlist_id']:
            raise ValueError('La playlist anterior cambió. Genera nuevamente.')
        main = list(session['main'])
        for t in main:
            if t: excluded.update(identities(t))
        for i, candidates in session['pending'].items():
            uri = selections[str(i)]
            if uri not in candidates:
                raise ValueError('Candidato inválido.')
            t = candidates[uri][0]
            if identities(t) & excluded:
                raise ValueError('La selección contiene una canción duplicada.')
            main[i] = t
            excluded.update(identities(t))
        result = self.finish(playlist, main, session['words'], session['family'], excluded)
        if result['status'] == 'success': self.session = None
        return result

    def find_word_track(self, word, library, excluded, family):
        def eligible(t):
            return (usable(t) and not identities(t) & excluded
                    and not (family and t.get('explicit')))

        terms = word_search_terms(word)
        eligible_library = [t for t in library if eligible(t)]
        for term in terms:
            candidates = [t for t in eligible_library if matches_word_search(t, term)]
            if candidates:
                # Deduplicate by URI before drawing at random.
                unique = {t['uri']:t for t in candidates}
                return rng.choice(list(unique.values())), 'library', term

        # Only search the general catalog once the saved library is exhausted.
        # Unqualified searches can return matches by title or artist.
        for term in terms:
            for t in self.search(term):
                if eligible(t) and matches_word_search(t, term):
                    return t, 'spotify_search', term
        return None, None, None

    def finish(self, playlist, main, words, family, excluded):
        library = self.get_library()
        words = list(words)
        rng.shuffle(words)
        extras, details, missing = [], [], []
        for word in words:
            t, source, term = self.find_word_track(word, library, excluded, family)
            if t is None:
                missing.append(word)
                continue
            extras.append(t)
            excluded.update(identities(t))
            details.append({'word':word, 'search_term':term,
                            'shortened':term != normalize(word),
                            'title':t['name'],
                            'artist':', '.join(a['name'] for a in t['artists']),
                            'source':source, 'position':len(extras)*11})
        if missing:
            return {'status':'incomplete', 'missing_words':missing, 'playlist_changed':False}
        ordered = build_playlist_order(main, extras)
        if playlist is None:
            playlist = self.request('POST','/me/playlists',json={'name':NAME,'public':False,'description':'Music Game | 5 bloques de 11 canciones'})
        if playlist.get('public') is True:
            self.request('PUT', f"/playlists/{playlist['id']}", json={'public':False})
        self.replace(playlist['id'], ordered)
        return {'status':'success','playlist_id':playlist['id'],'playlist_url':'https://open.spotify.com/playlist/'+playlist['id'], 'total_tracks':55,'word_matches':details, 'tracks':[{'position':i,'title':t['name'],'artist':', '.join(a['name'] for a in t['artists'])} for i,t in enumerate(ordered,1)]}
