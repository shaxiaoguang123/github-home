"""Independent acceptance regressions for concrete restore/resource edge cases."""
import hashlib
import io
import json
import sqlite3
import zipfile

import pytest
from fastapi import HTTPException

from app import backup


def valid_backup_bytes():
    item = backup.create_backup()
    return (backup.BACKUP_DIR / item['filename']).read_bytes()


def rebuild_archive(raw, *, extras=None, mutate_database=None, tmp_path=None):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = {name: archive.read(name) for name in archive.namelist() if name != 'manifest.json'}
        manifest = json.loads(archive.read('manifest.json'))
    if mutate_database:
        path = tmp_path / 'mutated.sqlite3'
        path.write_bytes(members['database.sqlite3'])
        conn = sqlite3.connect(path)
        try:
            mutate_database(conn)
            conn.commit()
            conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        finally:
            conn.close()
        members['database.sqlite3'] = path.read_bytes()
    members.update(extras or {})
    manifest['files'] = [{'path': name, 'size': len(content), 'sha256': hashlib.sha256(content).hexdigest()} for name, content in members.items()]
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
        archive.writestr('manifest.json', json.dumps(manifest))
    return output.getvalue()


@pytest.mark.parametrize('alias', ['uploads//probe.txt', 'uploads/./probe.txt'])
def test_restore_rejects_normalized_path_aliases(admin_client, alias):
    raw = rebuild_archive(valid_backup_bytes(), extras={'uploads/probe.txt': b'first validated value', alias: b'second value would overwrite same staged file'})
    with pytest.raises(HTTPException) as caught:
        backup.validate_backup(raw)
    assert caught.value.status_code == 422


def test_restore_rejects_different_schema_with_matching_columns(admin_client, tmp_path):
    def remove_singleton_constraint(conn):
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='admin_users'").fetchone()[0]
        assert 'CHECK (id = 1)' in sql
        conn.execute('PRAGMA writable_schema=ON')
        conn.execute("UPDATE sqlite_master SET sql=? WHERE name='admin_users'", (sql.replace('CHECK (id = 1)', 'CHECK (id >= 1)'),))
        conn.execute('PRAGMA writable_schema=OFF')
    raw = rebuild_archive(valid_backup_bytes(), mutate_database=remove_singleton_constraint, tmp_path=tmp_path)
    # Confirm the altered schema is in the archived DB itself, not an unflushed WAL.
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        packaged = tmp_path / 'verify-packaged.sqlite3'
        packaged.write_bytes(archive.read('database.sqlite3'))
    connection = sqlite3.connect(packaged)
    try:
        assert 'CHECK (id >= 1)' in connection.execute("SELECT sql FROM sqlite_master WHERE name='admin_users'").fetchone()[0]
    finally:
        connection.close()
    with pytest.raises(HTTPException) as caught:
        backup.validate_backup(raw)
    assert caught.value.status_code == 422


@pytest.mark.parametrize('malicious', ['root', 'other_token', 'outside', 'unknown_phase'])
def test_restore_journal_cannot_remove_unrelated_directory(monkeypatch, tmp_path, malicious):
    data = tmp_path / 'isolated-recovery'
    data.mkdir()
    uploads = data / 'uploads'
    uploads.mkdir()
    token = 'a' * 32
    stage = data / f'.restore-{token}'
    journal = data / 'restore-journal.json'
    sentinel = data / 'keep-me.txt'
    sentinel.write_text('must survive invalid recovery')
    info = {'old_db': str(data / f'.old-database-{token}'), 'old_uploads': str(data / f'.old-uploads-{token}'), 'stage': str(stage), 'phase': 'prepared'}
    if malicious == 'root':
        info['stage'] = str(data)
    elif malicious == 'other_token':
        info['stage'] = str(data / ('.restore-' + 'b' * 32))
    elif malicious == 'outside':
        info['stage'] = str(tmp_path / '.restore-outside')
    else:
        info['phase'] = 'invented'
    journal.write_text(json.dumps(info))
    for key, value in [('DATA_DIR', data), ('DB_PATH', data / 'workspace.sqlite3'), ('UPLOAD_DIR', uploads), ('JOURNAL', journal)]:
        monkeypatch.setattr(backup, key, value)
    with pytest.raises(RuntimeError):
        backup.recover_interrupted_restore()
    assert sentinel.read_text() == 'must survive invalid recovery'


def test_pdf_render_scale_is_bounded_for_extreme_media_boxes():
    from app.ocr_worker import render_scale
    for width, height in [(1e12, 1e12), (1, 1e10), (612, 792)]:
        scale = render_scale(width, height)
        assert width * scale <= 2200.001 and height * scale <= 2200.001
    for width, height in [(0, 10), (float('nan'), 50), (50, float('inf')), (-100, 100)]:
        with pytest.raises(ValueError):
            render_scale(width, height)


@pytest.mark.ocr
def test_actual_extreme_pdf_page_is_rendered_with_pixel_bound(admin_client, monkeypatch):
    from pypdf import PdfWriter

    from app import ocr_worker

    def unexpected_ocr():
        raise AssertionError("a uniform page must not load the OCR model")

    monkeypatch.setattr(ocr_worker, "get_ocr", unexpected_ocr)
    writer = PdfWriter()
    writer.add_blank_page(width=10_000_000, height=10_000_000)
    data = io.BytesIO()
    writer.write(data)
    uploaded = admin_client.post('/api/import', files={'file': ('extreme-original.pdf', data.getvalue(), 'application/pdf')})
    assert uploaded.status_code == 200
    job_id = uploaded.json()['id']
    ocr_worker.process_job(job_id)
    result = admin_client.get(f'/api/import/{job_id}').json()
    assert result['status'] == 'ready'
    assert result['pages'][0]['width'] <= 2200
    assert result['pages'][0]['height'] <= 2200
    assert result['pages'][0]['method'] == 'blank-page'
    assert admin_client.get(result['pages'][0]['preview_url']).status_code == 200
    assert result['pages'][0]['blocks'] == []
    assert '未识别到文字' in result['error']


def test_worker_log_rotation_is_bounded(monkeypatch, tmp_path):
    import logging
    from logging.handlers import RotatingFileHandler

    from app import ocr_worker
    root = logging.getLogger()
    previous_handlers = list(root.handlers)
    previous_level = root.level
    monkeypatch.setattr(ocr_worker, 'DATA_DIR', tmp_path)
    try:
        root.handlers = []
        ocr_worker.configure_worker_logging()
        handler = next(h for h in root.handlers if isinstance(h, RotatingFileHandler))
        assert handler.maxBytes == 2 * 1024 * 1024 and handler.backupCount == 2
        # Exercise real rotation with a smaller bound, without producing large files.
        handler.maxBytes = 256
        logger = logging.getLogger('acceptance.worker')
        for i in range(20):
            logger.warning('Synthetic job %s failed: ParseError', i)
        assert len(list(tmp_path.glob('ocr-worker.log*'))) <= 3
        assert (tmp_path / 'ocr-worker.log.1').exists()
    finally:
        for handler in root.handlers:
            if handler not in previous_handlers:
                handler.close()
        root.handlers = previous_handlers
        root.setLevel(previous_level)
