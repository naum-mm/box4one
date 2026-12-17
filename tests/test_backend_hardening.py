"""Backend hardening: unit checks that need no database and no network."""
import os

# CI and tests/compose.telegram.yaml always provide these; the defaults keep
# this module importable on a bare host.
os.environ.setdefault('WORKER_API_TOKEN', 'worker-test-token')
os.environ.setdefault('DOWNLOAD_ACCESS_WORD', 'download-test-only')
os.environ.setdefault('QUEUE_ACCESS_WORD', 'queue-test-only')
os.environ.setdefault('MARIADB_DATABASE', 'box4one_test')
os.environ.setdefault('MARIADB_USER', 'box4one')
os.environ.setdefault('MARIADB_PASSWORD', 'box4one-test-only')

import asyncio
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import anyio
from fastapi import HTTPException

from app.routers import jobs
from app.schemas import JobResponse
from app.security import verify_worker_token

SOURCE = Path(__file__).resolve().parents[1]
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "media-src 'self'; connect-src 'self'; font-src 'self'; object-src 'none'; "
       "base-uri 'self'; frame-ancestors 'none'; form-action 'self'")


class PublicErrorMessageTests(unittest.TestCase):
    def test_known_failures_map_to_short_public_messages(self):
        cases = [
            ('Задание остановлено: превышен предел размера задания, включая временные файлы.',
             'Превышен лимит размера задания'),
            ('Playlist limit exceeded: maximum 50 video items', 'Превышен лимит элементов плейлиста'),
            ('Задание прервано остановкой worker. Запустите загрузку повторно.',
             'Задание прервано. Запустите загрузку повторно'),
            ('No output files found', 'Не удалось получить файлы'),
        ]
        for error, expected in cases:
            job = SimpleNamespace(status='failed', error_message=error)
            self.assertEqual(jobs.public_error_message(job), expected)

    def test_unknown_failures_get_one_generic_message(self):
        job = SimpleNamespace(
            status='failed',
            error_message='ERROR: unable to download video data: HTTP Error 403 https://10.0.0.8/secret')
        self.assertEqual(jobs.public_error_message(job),
                         'Не удалось обработать ссылку. Проверьте ссылку или попробуйте позже.')

    def test_non_failed_jobs_hide_error_details(self):
        for status in ('queued', 'downloading', 'processing', 'completed', 'expired'):
            job = SimpleNamespace(status=status, error_message='upstream details with paths /data/ytdlp')
            self.assertIsNone(jobs.public_error_message(job))
        self.assertIsNone(jobs.public_error_message(SimpleNamespace(status='failed', error_message=None)))


class PublicJobResponseTests(unittest.TestCase):
    def test_schema_has_no_source_url_field(self):
        self.assertNotIn('source_url', JobResponse.model_fields)

    def test_public_view_hides_link_and_raw_error(self):
        job = SimpleNamespace(
            job_code='abcd123456', source_url='https://private.example/secret?token=1', media_type='video',
            quality='720', status='failed', created_at=datetime(2026, 1, 1), started_at=None, completed_at=None,
            expires_at=None, total_items=3, completed_items=1,
            error_message='stderr: /data/ytdlp/jobs and https://internal/ url', files=[])
        response = jobs.build_job_response(job)
        self.assertEqual(response.status, 'failed')
        self.assertNotIn('source_url', response.model_dump())
        self.assertNotIn('secret', response.model_dump()['error_message'])
        self.assertEqual(response.model_dump()['error_message'],
                         'Не удалось обработать ссылку. Проверьте ссылку или попробуйте позже.')

    def test_completed_jobs_keep_ready_files_and_no_error(self):
        job = SimpleNamespace(
            job_code='abcd123457', source_url='https://private.example/secret', media_type='video',
            quality='720', status='completed', created_at=datetime(2026, 1, 1), started_at=None,
            completed_at=datetime(2026, 1, 1), expires_at=None, total_items=2, completed_items=2,
            error_message=None,
            files=[SimpleNamespace(id=1, filename='a.mp4', size_bytes=4, media_type='video', status='ready'),
                   SimpleNamespace(id=2, filename='b.mp4', size_bytes=5, media_type='video', status='missing')])
        response = jobs.build_job_response(job)
        self.assertIsNone(response.error_message)
        self.assertEqual([f.filename for f in response.files], ['a.mp4'])
        self.assertEqual(response.files[0].download_url, '/api/jobs/abcd123457/files/1/download')


class WorkerTokenTests(unittest.TestCase):
    def test_non_ascii_token_is_rejected_not_crashed(self):
        for bad in ('неверный-токен', 'token\udcff', ''):
            with self.assertRaises(HTTPException) as raised:
                verify_worker_token(bad)
            self.assertEqual(raised.exception.status_code, 401)

    def test_correct_token_passes(self):
        verify_worker_token(os.environ['WORKER_API_TOKEN'])  # Must not raise.


class ArchiveSendTimeoutTests(unittest.TestCase):
    def asgi_call(self, response, send):
        scope = {'type': 'http', 'http_version': '1.1', 'method': 'GET', 'path': '/',
                 'asgi': {'version': '3.0', 'spec_version': '2.3'}}

        async def receive():
            await anyio.sleep(0.05)
            return {'type': 'http.disconnect'}

        return asyncio.run(response(scope, receive, send))

    def test_stalled_client_times_out_and_releases_the_gate(self):
        events = []

        def chunks():
            try:
                yield b'zip-data'
            finally:
                events.append('closed')

        def release():
            events.append('released')

        response = jobs.ArchiveStreamingResponse(chunks(), release)

        async def stalled_send(message):
            events.append(message['type'])
            # The first write (response start) is quick; the timeout must hit
            # while the generator is suspended inside its try block.
            if message['type'] == 'http.response.body':
                await anyio.sleep(0.5)

        with patch.object(jobs, 'ARCHIVE_SEND_TIMEOUT_SECONDS', 0.01):
            with self.assertRaises(TimeoutError):
                self.asgi_call(response, stalled_send)

        self.assertEqual(events, ['http.response.start', 'http.response.body', 'closed', 'released'])

    def test_fast_client_finishes_and_releases_the_gate(self):
        events = []

        def chunks():
            yield b'zip-data'

        def release():
            events.append('released')

        response = jobs.ArchiveStreamingResponse(chunks(), release)

        async def fast_send(message):
            events.append(message['type'])

        self.asgi_call(response, fast_send)
        self.assertEqual(events, ['http.response.start', 'http.response.body', 'http.response.body',
                                  'released'])


class NginxTemplateTests(unittest.TestCase):
    def read(self, name):
        return (SOURCE / 'nginx' / name).read_text()

    def test_worker_api_is_not_proxied(self):
        for template in ('http.conf.template', 'https.conf.template'):
            config = self.read(template)
            self.assertIn('location ^~ /api/worker { return 404; }', config)

    def test_admission_endpoints_are_rate_limited(self):
        for template in ('http.conf.template', 'https.conf.template'):
            config = self.read(template)
            self.assertIn('limit_req_zone $binary_remote_addr zone=box4one_access:10m rate=10r/m;', config)
            self.assertIn('limit_req_zone $binary_remote_addr zone=box4one_jobs:10m rate=30r/m;', config)
            self.assertIn('limit_req zone=box4one_access burst=5 nodelay;', config)
            self.assertIn('limit_req zone=box4one_jobs burst=10 nodelay;', config)

    def test_security_headers_and_hsts(self):
        for template in ('http.conf.template', 'https.conf.template'):
            config = self.read(template)
            self.assertIn('add_header Content-Security-Policy "%s" always;' % CSP, config)
            self.assertIn('add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), '
                          'payment=(), usb=()" always;', config)
            # Locations with their own add_header must repeat the basics.
            self.assertEqual(config.count('add_header X-Content-Type-Options "nosniff" always;') >= 3, True)
        self.assertIn('add_header Strict-Transport-Security "max-age=31536000" always;',
                      self.read('https.conf.template'))
        self.assertNotIn('Strict-Transport-Security', self.read('http.conf.template'))

    def test_index_html_is_never_cached(self):
        for template in ('http.conf.template', 'https.conf.template'):
            config = self.read(template)
            self.assertIn('location = /index.html', config)
            self.assertIn('add_header Cache-Control "no-cache" always;', config)


if __name__ == '__main__':
    unittest.main()
