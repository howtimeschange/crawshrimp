"""Serialize batch mutations across threads/processes and publish complete files."""
import json
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path


_held = threading.local()


@contextmanager
def batch_lock(batch):
    raw = str(batch.get('json_path') or '').strip()
    if not raw:
        yield
        return
    path = Path(raw).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    held = getattr(_held, 'paths', None)
    if held is None:
        held = _held.paths = set()
    if path in held:
        yield
        return
    # SQLite supplies a portable interprocess lock; generation never holds it.
    db = sqlite3.connect(str(path) + '.lock.sqlite3', timeout=30)
    try:
        db.execute('BEGIN IMMEDIATE')
        held.add(path)
        try:
            yield
        finally:
            held.remove(path)
    finally:
        db.close()


def read_latest(batch):
    raw = str(batch.get('json_path') or '').strip()
    path = Path(raw).expanduser() if raw else None
    if path and path.is_file():
        latest = json.loads(path.read_text(encoding='utf-8'))
        if not latest.get('json_path'):
            latest['json_path'] = str(path)
        return latest
    return batch


@contextmanager
def batch_transaction(batch):
    with batch_lock(batch):
        yield read_latest(batch)


def atomic_write_text(path, text):
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_batch(batch, render_board):
    if not str(batch.get('json_path') or '').strip():
        return
    with batch_lock(batch):
        latest = read_latest(batch)
        revision = int(latest.get('revision') or 0)
        if int(batch.get('revision') or 0) != revision:
            raise ValueError('审批批次已被更新，请重新读取后再保存；未覆盖最新结果')
        saved = {**batch, 'revision': revision + 1}
        board = render_board(saved) if saved.get('board_path') else None
        atomic_write_text(saved['json_path'], json.dumps(saved, ensure_ascii=False, indent=2, default=str))
        batch['revision'] = saved['revision']
        if board is not None:
            atomic_write_text(saved['board_path'], board)
