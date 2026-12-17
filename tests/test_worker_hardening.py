"""Worker hardening tests: job timeouts, dead letters, quarantine.

Loads worker.py into a private module with a controlled environment.
No yt-dlp/ffmpeg binaries are involved; the only spawned process is a
plain `python -c` sleeper used to verify group shutdown.
Run locally: python3 -m unittest tests.test_worker_hardening -v
"""
import importlib.util
import io
import itertools
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from yt_dlp import YoutubeDL

WORKER_PATH = Path(__file__).resolve().parents[1] / 'worker' / 'worker.py'
_module_names = itertools.count()

BASE_ENVIRONMENT = {
    'API_URL': 'http://backend:8000',
    'WORKER_API_TOKEN': 'unit-test-worker-token',
    'POLL_INTERVAL': '5',
    'VIDEO_PLAYLIST_LIMIT': '50',
    'AUDIO_PLAYLIST_LIMIT': '100',
    'MIN_FREE_GB': '2',
    'MAX_JOB_GB': '8',
    'DISK_CHECK_SECONDS': '1',
    'RETRY_MAX_SECONDS': '60',
    'JOB_TIMEOUT_SECONDS': '14400',
}


def load_worker(jobs_dir, extra=None, drop=()):
    """Import a fresh copy of worker.py bound to jobs_dir and test env."""
    environment = {**BASE_ENVIRONMENT, 'JOBS_DIR': str(jobs_dir), **(extra or {})}
    for name in drop:
        environment.pop(name, None)
    spec = importlib.util.spec_from_file_location(f'box4one_worker_{next(_module_names)}', WORKER_PATH)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, environment, clear=True):
        spec.loader.exec_module(module)
    return module


def http_error(code):
    return urllib.error.HTTPError('http://backend/x', code, 'error', Message(), io.BytesIO(b'{}'))


class WorkerHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.jobs = Path(self.temp.name) / 'jobs'
        self.jobs.mkdir()
        self.worker = load_worker(self.jobs)

    # =====================================================
    # Configuration and logging
    # =====================================================

    def test_log_records_utc_timestamps(self):
        self.assertIs(logging.Formatter.converter, time.gmtime)

    def test_storage_defaults(self):
        worker = load_worker(self.jobs, drop=('MAX_JOB_GB', 'JOB_TIMEOUT_SECONDS'))
        self.assertEqual(worker.MAX_JOB_BYTES, 8 * 1024**3)
        self.assertEqual(worker.JOB_TIMEOUT_SECONDS, 14400)

    def test_invalid_timeout_settings_rejected(self):
        for name, value in (('JOB_TIMEOUT_SECONDS', '0'), ('MAX_JOB_GB', '-1')):
            with self.assertRaises(RuntimeError, msg=f'{name}={value}'):
                load_worker(self.jobs, extra={name: value})

    # =====================================================
    # Filesystem safety
    # =====================================================

    def test_safe_job_directory_rejects_unsafe_codes(self):
        worker = self.worker
        for code in ('ABC123DEF4', 'short', 'abc123def4/evil', '../escape', ''):
            with self.assertRaises(RuntimeError, msg=code):
                worker.safe_job_directory(code)
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (self.jobs / 'abc123def4').symlink_to(outside)
        with self.assertRaises(RuntimeError):
            worker.safe_job_directory('abc123def4')
        directory = worker.safe_job_directory('zzz999zzz0')
        self.assertEqual(directory.parent.resolve(), self.jobs.resolve())

    def test_collect_files_ignores_marker_and_hidden_files(self):
        worker = self.worker
        job_dir = self.jobs / 'abc123def4'
        job_dir.mkdir()
        (job_dir / 'video.mp4').write_bytes(b'data')
        (job_dir / '.box4one-ready').touch()
        (job_dir / 'notes.txt').write_text('x')
        files = worker.collect_files({'media_type': 'video'}, job_dir)
        self.assertEqual([item['filename'] for item in files], ['video.mp4'])

    # =====================================================
    # Video format selection
    # =====================================================

    def test_quality_limits_the_short_side(self):
        sizes = [(240, 426), (360, 640), (480, 854), (720, 1280), (1080, 1920), (1440, 2560)]
        audio = dict(format_id='audio', ext='m4a', acodec='mp4a.40.2', vcodec='none',
                     url='https://example.com/audio')
        with YoutubeDL({'quiet': True}, auto_init=False) as ydl:
            for quality in (480, 720, 1080):
                select = ydl.build_format_selector(self.worker.build_video_format(str(quality)))
                for orientation, dimensions in (
                    ('portrait', sizes),
                    ('landscape', [(h, w) for w, h in sizes]),
                    ('square', [(w, w) for w, _ in sizes]),
                ):
                    for combined in (True, False):
                        with self.subTest(quality=quality, orientation=orientation, combined=combined):
                            formats = [] if combined else [audio]
                            for w, h in dimensions:
                                formats.append(dict(
                                    format_id=f'{w}x{h}', width=w, height=h, ext='mp4',
                                    vcodec='avc1.4D401E', acodec='mp4a.40.2' if combined else 'none',
                                    protocol='https', url='https://example.com/video',
                                ))
                            result, = select({'formats': formats, 'incomplete_formats': False})
                            self.assertEqual(min(result['width'], result['height']), quality)

    # =====================================================
    # Source URL normalization
    # =====================================================

    def test_short_clip_url_becomes_single_video_url(self):
        worker = self.worker
        with patch.object(worker, 'supports_clip_host', return_value=True) as supported:
            self.check_clip_urls(worker)
            self.assertEqual([call.args[0] for call in supported.call_args_list],
                             ['rt.media.example', 'www.media.example', 'media.example'])

    def check_clip_urls(self, worker):
        for source, expected in (
            ('https://rt.media.example/shorties/abc456',
             'https://rt.media.example/view_video.php?viewkey=abc456'),
            ('https://www.media.example/shorties/abc123/?utm=1#tag',
             'https://www.media.example/view_video.php?viewkey=abc123'),
            ('http://media.example/shorties/AbC_12-3',
             'http://media.example/view_video.php?viewkey=AbC_12-3'),
        ):
            with self.subTest(source=source):
                self.assertEqual(worker.normalize_source_url(source), expected)

    def test_normalize_source_url_keeps_other_urls(self):
        worker = self.worker
        for source in (
            'https://other.example/clips/123',
            'https://rt.media.example/view_video.php?viewkey=abc456',
            'https://rt.media.example/shorties/',
            'https://rt.media.example/shorties/abc/extra',
            'https://media.example.evil.example/shorties/abc',
            'https://notmedia.example/shorties/abc',
            'https://media.example/shorties/abc',
            '',
        ):
            with self.subTest(source=source):
                self.assertEqual(worker.normalize_source_url(source), source)

    # =====================================================
    # Job timeout
    # =====================================================

    def test_check_raises_timeout_after_deadline(self):
        guard = self.worker.StorageGuard(self.jobs / 'abc123def4', timeout_seconds=60)
        guard.deadline = time.monotonic() - 1
        with self.assertRaises(self.worker.JobTimeoutError):
            guard.check()

    def test_deadline_prevents_new_processes(self):
        worker = self.worker
        guard = worker.StorageGuard(self.jobs / 'abc123def4', timeout_seconds=60)
        guard.deadline = time.monotonic() - 1
        worker.active_guard = guard
        try:
            with self.assertRaises(worker.JobTimeoutError):
                worker.start_process([sys.executable, '-c', 'pass'])
        finally:
            worker.active_guard = None

    def test_guard_lock_allows_reentrant_termination(self):
        # The SIGTERM handler may call terminate() from the same thread
        # that holds the lock inside start_process(); it must not deadlock.
        guard = self.worker.StorageGuard(self.jobs / 'abc123def4')
        with guard.lock:
            with guard.lock:
                guard.terminate()

    def test_watch_kills_process_group_on_deadline(self):
        worker = self.worker
        guard = worker.StorageGuard(self.jobs / 'abc123def4', timeout_seconds=0.02)
        worker.active_guard = guard
        self.addCleanup(setattr, worker, 'active_guard', None)
        process = worker.start_process(
            [sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(guard.stopped.set)
        try:
            with patch.object(worker, 'DISK_CHECK_SECONDS', 0.05):
                guard.thread.start()
                deadline = time.monotonic() + 15
                while process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
        finally:
            guard.stopped.set()
            guard.thread.join(5)
        self.assertIsNotNone(process.returncode)
        self.assertLess(process.returncode, 0)
        self.assertIsInstance(guard.error, worker.JobTimeoutError)
        self.assertIn('лимит времени', str(guard.error))

    # =====================================================
    # Malformed job records
    # =====================================================

    def test_process_job_rejects_invalid_job_record(self):
        worker = self.worker
        reported = []

        def fake(path, method='POST', payload=None, strict=False):
            reported.append((path, payload))
            return None

        with patch.object(worker, 'api_request', side_effect=fake):
            with self.assertLogs(level='ERROR'):
                worker.process_job({'job_code': 'BAD-CODE!!'})
            with self.assertLogs(level='ERROR'):
                worker.process_job({'unexpected': 'record'})

        self.assertIsNone(worker.active_guard)
        self.assertEqual(reported, [('/api/worker/jobs/BAD-CODE!!/failed',
                                    {'error_message': 'Задание отклонено: некорректный код задания.'})])

    # =====================================================
    # Durable delivery: dead letters and temporary errors
    # =====================================================

    def test_complete_record_rejected_permanently_is_dead_lettered(self):
        worker = self.worker
        code = 'abc123def4'
        job_dir = self.jobs / code
        job_dir.mkdir()
        (job_dir / 'video.mp4').write_bytes(b'ready')
        worker.save_pending(code, 'complete', {'files': [{'filename': 'video.mp4'}]})

        def reject(path, method='POST', payload=None, strict=False):
            if path == '/api/worker/jobs/active':
                return []
            raise http_error(409)

        with patch.object(worker, 'api_request', side_effect=reject):
            with self.assertLogs(level='CRITICAL') as logs:
                worker.reconcile()

        self.assertTrue((worker.DEAD_DIR / f'{code}.json').exists())
        self.assertFalse((worker.STATE_DIR / f'{code}.json').exists())
        # Ready files are kept in place for manual recovery.
        self.assertTrue((job_dir / 'video.mp4').exists())
        output = '\n'.join(logs.output)
        self.assertIn('409', output)
        self.assertIn(str(job_dir), output)

    def test_failed_record_rejected_permanently_keeps_directory(self):
        worker = self.worker
        code = 'abc123def4'
        job_dir = self.jobs / code
        job_dir.mkdir()
        worker.save_pending(code, 'failed', {'error_message': 'x'})

        def reject(path, method='POST', payload=None, strict=False):
            if path == '/api/worker/jobs/active':
                return []
            raise http_error(404)

        with patch.object(worker, 'api_request', side_effect=reject):
            with self.assertLogs(level='ERROR'):
                worker.reconcile()

        self.assertTrue((worker.DEAD_DIR / f'{code}.json').exists())
        self.assertFalse((worker.STATE_DIR / f'{code}.json').exists())
        # Never delete files the backend did not confirm the failure for.
        self.assertTrue(job_dir.exists())

    def test_broken_record_is_dead_lettered_and_queue_continues(self):
        worker = self.worker
        worker.STATE_DIR.mkdir(exist_ok=True)
        (worker.STATE_DIR / 'zzbroken01.json').write_text('{not json')
        good = 'goodcode12'
        worker.save_pending(good, 'failed', {'error_message': 'x'})
        seen = []

        def fake(path, method='POST', payload=None, strict=False):
            if path == '/api/worker/jobs/active':
                return []
            seen.append(path)
            self.assertEqual(path, f'/api/worker/jobs/{good}/failed')
            return {'job_code': good, 'status': 'failed'}

        with patch.object(worker, 'api_request', side_effect=fake):
            worker.reconcile()

        self.assertTrue((worker.DEAD_DIR / 'zzbroken01.json').exists())
        self.assertFalse((worker.STATE_DIR / 'zzbroken01.json').exists())
        self.assertFalse((worker.STATE_DIR / f'{good}.json').exists())
        self.assertEqual(seen, [f'/api/worker/jobs/{good}/failed'])

    def test_temporary_errors_still_block_delivery(self):
        worker = self.worker
        code = 'abc123def4'
        worker.save_pending(code, 'failed', {'error_message': 'x'})
        record = worker.STATE_DIR / f'{code}.json'
        for error in (urllib.error.URLError('backend down'), http_error(500), http_error(429)):
            with patch.object(worker, 'api_request', side_effect=error):
                with self.assertRaises(type(error)):
                    worker.deliver_pending(record)
        self.assertTrue(record.exists())
        self.assertFalse(worker.DEAD_DIR.exists())

    # =====================================================
    # Quarantine of ready files for interrupted jobs
    # =====================================================

    def active_backend(self, code):
        worker = self.worker
        calls = []

        def fake(path, method='POST', payload=None, strict=False):
            calls.append(path)
            if path == '/api/worker/jobs/active':
                return [{'job_code': code, 'status': 'downloading'}]
            if path == f'/api/worker/jobs/{code}/failed':
                return {'job_code': code, 'status': 'failed'}
            raise AssertionError(path)

        return fake, calls

    def test_interrupted_ready_job_is_preserved_and_marked_failed(self):
        worker = self.worker
        code = 'abc123def4'
        job_dir = self.jobs / code
        job_dir.mkdir()
        (job_dir / 'video.mp4').write_bytes(b'ready')
        (job_dir / worker.READY_MARKER).touch()
        fake, calls = self.active_backend(code)

        with patch.object(worker, 'api_request', side_effect=fake):
            with self.assertLogs(level='CRITICAL') as logs:
                worker.reconcile()

        preserved = worker.PRESERVED_DIR / code
        self.assertTrue((preserved / 'video.mp4').exists())
        self.assertIn(str(preserved), '\n'.join(logs.output))
        self.assertFalse(job_dir.exists())
        self.assertIn(f'/api/worker/jobs/{code}/failed', calls)
        self.assertFalse((worker.STATE_DIR / f'{code}.json').exists())

    def test_interrupted_incomplete_job_is_cleaned_up(self):
        worker = self.worker
        code = 'abc123def4'
        job_dir = self.jobs / code
        job_dir.mkdir()
        (job_dir / 'video.part').write_bytes(b'partial')
        fake, calls = self.active_backend(code)

        with patch.object(worker, 'api_request', side_effect=fake):
            worker.reconcile()

        self.assertFalse(job_dir.exists())
        self.assertFalse(worker.PRESERVED_DIR.exists())
        self.assertEqual(calls, ['/api/worker/jobs/active', f'/api/worker/jobs/{code}/failed'])

    def test_preserve_rejects_symlinked_quarantine(self):
        worker = self.worker
        code = 'abc123def4'
        job_dir = self.jobs / code
        job_dir.mkdir()
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (self.jobs / '.preserved').symlink_to(outside)
        with self.assertRaises(RuntimeError):
            worker.preserve_ready_directory(code)
        self.assertTrue(job_dir.exists())


if __name__ == '__main__':
    unittest.main()
