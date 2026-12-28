"""Opt-in offline index of public post images. Only add() creates a database.

find() ranks candidates, it never certifies a visual match. Compare the returned
JPEG again, or compare previewSHA256 with the SHA-256 of the original query.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import io
import ipaddress
from pathlib import Path
import re
import sqlite3
from struct import error as StructError
import threading
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

from photo import FORMATS, rgb
from sources import candidate, iso_date, valid

MAX_ITEMS = 1500
MAX_BYTES = 128 * 1024 * 1024
MAX_JPEG = 256 * 1024
_APP_ID = 0x534C4931  # SLI1
_LOCK = threading.RLock()
_LABELS = ('Вложение публикации', 'Превью страницы', 'Миниатюра поиска')
_COLUMNS = ('url', 'title', 'date', 'dateSource', 'originEngine', 'compared', 'pageStatus',
            'checkedUTC', 'pageSHA256', 'previewSHA256', 'indexedUTC')


def _public(url):
    """Reject non-public literals without resolving names or touching the network."""
    if not valid(url):
        return False
    try:
        host = urlsplit(url).hostname.rstrip('.').encode('idna').decode()
        url.encode('utf8')
    except UnicodeError:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return ('.' in host and not host.endswith(('.localhost', '.local', '.internal', '.lan'))
                and not re.fullmatch(r'(?:0x[a-f0-9]+|\d+)', host.rsplit('.', 1)[1])
                and all(re.fullmatch('[a-z0-9-]+', part) for part in host.split('.')))
    return address.is_global and not address.is_multicast


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    return ' '.join(value[:limit].split()).encode('utf8', 'replace').decode()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _image(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 12 * 1024 * 1024:
        return None
    try:
        with Image.open(io.BytesIO(raw), formats=FORMATS) as src:
            if src.width * src.height > 20_000_000 or min(src.size) < 8:
                return None
            src.thumbnail((768, 768), Image.Resampling.LANCZOS)
            image = rgb(src)
            image.info.clear()
            return image
    except (OSError, ValueError, SyntaxError, OverflowError, StructError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        return None


def _compact(image):
    for side, quality in ((768, 86), (600, 80), (448, 74)):
        image.thumbnail((side, side), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, 'JPEG', quality=quality)
        if out.tell() <= MAX_JPEG:
            return out.getvalue()
    raise ValueError('Превью превышает лимит индекса')


# A whole-frame signature plus overlapping tiles for off-centre crops.
_BOXES = [(0, 0, 24, 24)]
for _w, _h in ((16, 16), (20, 20), (24, 16), (16, 24)):
    for _x in sorted({0, (24-_w)//2, 24-_w}):
        for _y in sorted({0, (24-_h)//2, 24-_h}):
            _BOXES.append((_x, _y, _x+_w, _y+_h))
_FEATURE_SIZE = 64 * len(_BOXES) + 3


def _fingerprints(image):
    grid = image.convert('L').resize((24, 24), Image.Resampling.LANCZOS)
    tiles = [grid.crop(box).resize((8, 8), Image.Resampling.BILINEAR).tobytes() for box in _BOXES]
    return b''.join(tiles) + image.resize((1, 1), Image.Resampling.BOX).tobytes()


def _rank(features, query):
    """Compare full frames to tiles in both directions. No JPEG decoding per row."""
    matrix = np.frombuffer(b''.join([query, *features]), dtype=np.uint8).reshape(-1, _FEATURE_SIZE)
    colors = matrix[:, -3:].astype(np.float32)
    tiles = matrix[:, :-3].astype(np.float32).reshape(len(matrix), -1, 64)
    tiles -= tiles.mean(axis=2, keepdims=True)
    norms = np.sqrt(np.einsum('ijk,ijk->ij', tiles, tiles))
    tiles /= np.maximum(norms, 1)[:, :, None]
    base = tiles[0].reshape(-1, 8, 8)
    variants = np.stack([np.rot90(view, k, (1, 2)) for view in (base, base[:, :, ::-1])
                         for k in range(4)]).reshape(8, -1, 64)
    one = np.einsum('tn,vn->tv', tiles[1:, 0], variants[:, 0]).max(axis=1)
    crops = np.einsum('tkn,vn->tkv', tiles[1:, 1:], variants[:, 0]).max(axis=(1, 2))
    reverse = np.einsum('tn,vkn->tvk', tiles[1:, 0], variants[:, 1:]).max(axis=(1, 2))
    color_diff = np.abs(colors[1:] - colors[0]).mean(axis=1) / 255
    return np.maximum(one, np.maximum(crops, reverse) - .045) - .08 * color_diff


class Index:
    def __init__(self, path: Path):
        self.path = Path(path).absolute()
        if str(self.path).startswith('\\\\'):
            raise ValueError('Для индекса нужна локальная папка')

    @contextmanager
    def _open(self, write=False):
        # Writers are serialized across processes by SQLite and in-process by
        # the lock, including the first schema creation. No long-lived handles.
        with _LOCK:
            if self.path.is_symlink():
                raise ValueError('Для индекса нужен обычный файл')
            if write:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            uri = self.path.as_uri() + ('?mode=rwc' if write else '?mode=ro')
            with closing(sqlite3.connect(uri, uri=True, timeout=4)) as db, db:
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 512 * 1024)
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('PRAGMA temp_store=MEMORY')
                db.execute('PRAGMA foreign_keys=ON')
                if write:
                    db.execute('PRAGMA secure_delete=ON')
                    if not db.execute('PRAGMA page_count').fetchone()[0]:
                        db.execute('PRAGMA auto_vacuum=FULL')
                    page_size = db.execute('PRAGMA page_size').fetchone()[0]
                    db.execute(f'PRAGMA max_page_count={MAX_BYTES // page_size}')
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                app_id = db.execute('PRAGMA application_id').fetchone()[0]
                if write and not app_id and not db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone():
                    db.execute(f'PRAGMA application_id={_APP_ID}')
                    db.execute('''CREATE TABLE posts (
                        id INTEGER PRIMARY KEY, slot TEXT NOT NULL, features BLOB NOT NULL,
                        url TEXT NOT NULL, title TEXT, date TEXT, dateSource TEXT, originEngine TEXT,
                        compared TEXT, pageStatus TEXT, checkedUTC TEXT, pageSHA256 TEXT,
                        previewSHA256 TEXT NOT NULL, indexedUTC TEXT, size INTEGER NOT NULL,
                        UNIQUE(url, slot), UNIQUE(url, previewSHA256))''')
                    db.execute('''CREATE TABLE images (
                        id INTEGER PRIMARY KEY REFERENCES posts(id) ON DELETE CASCADE,
                        jpeg BLOB NOT NULL)''')
                elif app_id != _APP_ID:
                    raise ValueError('Файл не является индексом публикаций «Следа»')
                yield db

    def add(self, row: dict, raw: bytes) -> bool:
        """Save a verified source binding, never the caller's verdict or EXIF."""
        if not isinstance(row, dict) or not _public(row.get('url')):
            return False
        label = row.get('compared')
        if label not in _LABELS or row.get('localIndex'):
            return False
        image = _image(raw)
        if image is None:
            return False
        digest = sha256(raw).hexdigest()
        if row.get('previewSHA256') and row['previewSHA256'] != digest:
            return False
        url = row['url'].split('#')[0]
        thumb = row.get('thumb')
        # Signed media links may contain credentials and must not survive here.
        slot = sha256(thumb.encode('utf8','replace')).hexdigest() if valid(thumb) else digest
        page_hash = _text(row.get('pageSHA256'), 65)
        stamp = _text(row.get('checkedUTC'), 48)
        date = iso_date(row.get('date'))
        fields = (url, _text(row.get('title'), 230), date, _text(row.get('dateSource'), 80) if date else '',
                  _text(row.get('engine'), 80), label, _text(row.get('pageStatus'), 150),
                  stamp if iso_date(stamp) else '', page_hash if re.fullmatch('[0-9a-f]{64}', page_hash) else '',
                  digest, _now())
        features = _fingerprints(image)
        jpeg = _compact(image)
        # Bound total storage, with room for page allocation, keys and indexes.
        size = len(jpeg) + len(features) + len(''.join(fields).encode()) + len(url.encode())*2 + 8192
        budget = MAX_BYTES * 3 // 4
        if size > budget:
            return False
        with self._open(write=True) as db:
            if label == 'Миниатюра поиска' or row.get('pageStatus'):
                better = db.execute('''SELECT 1 FROM posts WHERE url=? AND (slot=? OR previewSHA256=?)
                                     AND compared != 'Миниатюра поиска' AND pageStatus='' ''',
                                    (url, slot, digest)).fetchone()
                if better:
                    return False
            db.execute('DELETE FROM posts WHERE url=? AND (slot=? OR previewSHA256=?)', (url, slot, digest))
            total = size
            for i, (uid, weight) in enumerate(db.execute('SELECT id,size FROM posts ORDER BY id DESC')):
                total += weight
                if i >= MAX_ITEMS-1 or total > budget:
                    db.execute('DELETE FROM posts WHERE id<=?', (uid,))
                    break
            columns = ('slot', 'features', *_COLUMNS, 'size')
            sql = f"INSERT INTO posts ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
            uid = db.execute(sql, (slot, features, *fields, size)).lastrowid
            db.execute('INSERT INTO images VALUES (?,?)', (uid, jpeg))
        return True

    def find(self, raw: bytes, limit: int = 12, original_sha: str = '') -> list[tuple[dict, bytes]]:
        """Rank by original file digest first, then by the supplied image's visual fingerprints."""
        if not self.path.is_file() or limit <= 0:
            return []
        image = _image(raw)
        if image is None:
            return []
        digest = (original_sha.lower() if isinstance(original_sha, str) and
                  re.fullmatch('[a-fA-F0-9]{64}', original_sha) else sha256(raw).hexdigest())
        results = []
        with self._open() as db:
            rows = db.execute('''SELECT id,previewSHA256,features FROM posts
                                 WHERE length(features)=? ORDER BY id DESC LIMIT ?''',
                              (_FEATURE_SIZE, MAX_ITEMS)).fetchall()
            if not rows:
                return []
            scores = _rank([r[2] for r in rows], _fingerprints(image))
            order = sorted(range(len(rows)), key=lambda i: (rows[i][1] == digest, scores[i]), reverse=True)
            for i in order:
                item = db.execute(f'''SELECT {','.join(_COLUMNS)},jpeg FROM posts JOIN images USING(id)
                                     WHERE id=? AND length(jpeg)<=?''', (rows[i][0], MAX_JPEG)).fetchone()
                if not item:
                    continue
                fields = dict(zip(_COLUMNS, item[:-1]))
                if not _public(fields['url']) or fields['compared'] not in _LABELS:
                    continue
                result = candidate(fields['url'], fields['title'], 'Локальный индекс')
                result.pop('thumb', None)
                result.update(fields, localIndex=True)
                if fields['compared'] == 'Вложение публикации':
                    result['kind'] = 'Публикация'
                results.append((result, item[-1]))
                if len(results) >= min(limit, 48):
                    break
        return results

    def clear(self):
        if self.path.is_file():
            with self._open(write=True) as db:
                db.execute('DELETE FROM posts')

    def stats(self) -> dict:
        if not self.path.is_file():
            return {'count': 0, 'bytes': 0}
        with self._open() as db:
            count = db.execute('SELECT count(*) FROM posts').fetchone()[0]
            pages = db.execute('PRAGMA page_count').fetchone()[0]
            size = db.execute('PRAGMA page_size').fetchone()[0]
        return {'count': count, 'bytes': pages * size if count else 0}
