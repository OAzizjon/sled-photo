"""Local evidence bundle. Also shipped as verify.py in the bundle itself.

Run the trusted copy with: python -B dossier.py FILE.zip
Integrity is relative to the enclosed manifest, not a signature of authorship.
This module uses only the standard library. It never extracts or runs ZIP members.
"""
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import sys
import zipfile


_MIB = 1024 * 1024
_MAX_BYTES = 256 * _MIB
_MAX_IMAGES = 128
_SUMS = 'SHA256SUMS.txt'
_FILES = {'report.json': 32 * _MIB, 'index.html': 32 * _MIB,
          'verify.py': 128 * 1024, _SUMS: 64 * 1024}
_IMAGE = re.compile(r'images/([a-zA-Z0-9_-]{1,128})\.jpg')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.I)
_END = struct.Struct('<4s4H2IH')  # ZIP end-of-central-directory record


def _require(ok, message='Повреждена структура архива'):
    if not ok:
        raise ValueError(message)


def _limit(name):
    if name in _FILES:
        return _FILES[name]
    match = _IMAGE.fullmatch(name)
    _require(match and not _DEVICE.fullmatch(match[1]), 'Недопустимое имя иллюстрации')
    return 16 * _MIB


def _check_names(names):
    _require(len(_FILES) <= len(names) <= len(_FILES) + _MAX_IMAGES,
             'Неверное число файлов в архиве')
    _require(_FILES.keys() <= set(names), 'В архиве отсутствуют обязательные файлы')
    _require(len({name.lower() for name in names}) == len(names), 'Повтор имени в архиве')
    for name in names:
        _limit(name)


def _check_data(name, data):
    _require(isinstance(data, bytes) and 0 < len(data) <= _limit(name),
             'Файл пуст или превышен допустимый размер')
    if name.startswith('images/'):
        _require(data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9'),
                 'Для архива нужны иллюстрации JPEG')


def _manifest(digests):
    return ''.join(f'{digests[name]}  {name}\n' for name in sorted(digests)).encode('ascii')


def build(report: dict, images: dict[str, bytes], html: str) -> bytes:
    """Return a deterministic ZIP. Image keys are ASCII stems, without .jpg.

    The caller supplies trusted, escaped HTML and already prepared JPEGs. The
    archive preserves their bytes, including any metadata still present.
    """
    _require(isinstance(report, dict) and isinstance(images, dict) and isinstance(html, str),
             'Проверьте формат данных отчёта')
    _require(len(images) <= _MAX_IMAGES, 'В архив можно добавить до 128 иллюстраций')
    try:
        text = json.dumps(report, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2)
        files = {'report.json': (text + '\n').encode('utf-8'),
                 'index.html': html.encode('utf-8'),
                 'verify.py': Path(__file__).read_bytes().replace(b'\r\n', b'\n')}
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError('Не удалось преобразовать отчёт в UTF-8 и JSON') from exc
    for key, image in images.items():
        _require(isinstance(key, str), 'Ключ иллюстрации должен быть строкой')
        files[f'images/{key}.jpg'] = image
    _check_names([*files, _SUMS])
    for name, data in files.items():
        _check_data(name, data)
    _require(sum(map(len, files.values())) <= _MAX_BYTES, 'Архив превышает 256 МБ')
    files[_SUMS] = _manifest({name: hashlib.sha256(data).hexdigest() for name, data in files.items()})
    # Fixed timestamps and attributes keep output reproducible. JPEGs are already
    # compressed. Stored entries let the verifier reject expansion before reading.
    length = _END.size + sum(76 + 2 * len(name) + len(data) for name, data in files.items())
    _require(length <= _MAX_BYTES, 'Архив превышает 256 МБ')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', allowZip64=False) as archive:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, files[name], compress_type=zipfile.ZIP_STORED)
    return output.getvalue()


def _check_contents(names, read):
    actual = {}
    for name in names:
        if name != _SUMS:
            data = read(name)
            _check_data(name, data)
            actual[name] = hashlib.sha256(data).hexdigest()
    # Regenerate instead of parsing externally supplied paths from the manifest.
    _require(_manifest(actual) == read(_SUMS), 'Контрольные суммы не совпадают')


def _check_zip(stream):
    length = stream.seek(0, 2)
    _require(_END.size <= length <= _MAX_BYTES)
    stream.seek(-_END.size, 2)
    magic, disk, start, here, count, size, offset, comment = _END.unpack(stream.read(_END.size))
    # Bound directory parsing *before* zipfile creates one object per entry.
    _require(magic == b'PK\x05\x06' and disk == start == comment == 0 and here == count)
    _require(len(_FILES) <= count <= _MAX_IMAGES + len(_FILES))
    _require(offset + size + _END.size == length and 46 * count <= size <= 200 * count)
    stream.seek(-_END.size - 20, 2)
    _require(stream.read(4) != b'PK\x06\x07')  # no ZIP64 locator
    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        names = [entry.orig_filename for entry in entries]
        _require(len(entries) == count and archive.start_dir == offset)
        _check_names(names)
        _require(names == sorted(names))
        position, central = 0, offset
        for entry in entries:
            name = entry.orig_filename
            _require(name == entry.filename and entry.header_offset == position)
            _require(entry.date_time == (1980, 1, 1, 0, 0, 0))
            _require(entry.create_version == entry.extract_version == 20)
            _require(entry.reserved == entry.volume == entry.internal_attr == 0)
            _require(not entry.flag_bits and not entry.extra and not entry.comment)
            _require(entry.create_system == 3 and entry.external_attr == (stat.S_IFREG | 0o644) << 16)
            _require(entry.compress_type == zipfile.ZIP_STORED)
            _require(0 < entry.file_size == entry.compress_size <= _limit(name))
            # zipfile can accept a truncated final name/comment field. Check its
            # declared lengths against the exact canonical directory record.
            stream.seek(central + 28)
            _require(stream.read(6) == struct.pack('<HHH', len(name), 0, 0))
            central += 46 + len(name)
            # Reject local-only extra fields, alternate paths and inconsistent sizes.
            header = entry.FileHeader(zip64=False)
            stream.seek(position)
            _require(stream.read(len(header)) == header)
            position += len(header) + entry.file_size
        _require(position == offset and central == offset + size)
        _check_contents(names, archive.read)


def verify_bytes(payload: bytes) -> bool:
    """Validate an in-memory Sled ZIP without executing any embedded script."""
    if not isinstance(payload, bytes) or len(payload) > _MAX_BYTES:
        return False
    try:
        _check_zip(io.BytesIO(payload))
    except (ValueError, OSError, EOFError, RuntimeError, OverflowError, struct.error, zipfile.BadZipFile):
        return False
    return True


def _regular(path, folder=False):
    info = path.lstat()
    _require(not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    _require(stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode))
    return info.st_size


def _check_folder(root):
    """Check an already extracted directory, rejecting links and unexpected files."""
    _regular(root, folder=True)
    files = {}
    for path in root.iterdir():
        if path.name == 'images':
            _regular(path, folder=True)
            for item in path.iterdir():
                _require(len(files) < _MAX_IMAGES + len(_FILES))
                files['images/' + item.name] = item
        else:
            _require(path.name in _FILES)
            files[path.name] = path
    _check_names(files)
    total = 0
    for name, path in files.items():
        size = _regular(path)
        _require(0 < size <= _limit(name))
        total += size
    _require(total <= _MAX_BYTES)
    _check_contents(files, lambda name: files[name].read_bytes())


def main(args):
    if len(args) > 1 or (not args and Path(__file__).name != 'verify.py'):
        print(f'Usage: python -B {Path(__file__).name} FILE.zip', file=sys.stderr)
        return 2
    try:
        if args:
            with Path(args[0]).open('rb') as stream:
                _check_zip(stream)
        else:
            _check_folder(Path(__file__).absolute().parent)
    except (ValueError, OSError, EOFError, RuntimeError, OverflowError, struct.error, zipfile.BadZipFile):
        print('FAILED: invalid bundle, unreadable file or SHA-256 mismatch.', file=sys.stderr)
        return 1
    print('OK: all files match SHA256SUMS.txt. This does not authenticate the publisher.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
