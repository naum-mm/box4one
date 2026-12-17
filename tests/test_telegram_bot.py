import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter, TelegramNetworkError
from aiogram.methods import SendMessage, SendDocument
from aiogram.types import Message, Update
from telegram_bot.bot import API, APIError, App, BackendFile, STATUSES, make_bot, text, help_text

UID = 10000000001
JOB = dict(job_code='abc123def4', status='queued', completed_items=0, total_items=0,
           files=[], message_id=5, last_text='', terminal_notified=False)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if method.__api_method__ in {'sendMessage', 'editMessageText', 'sendDocument', 'sendVideo', 'sendAudio'}:
            return Message(message_id=5, date=0, chat={'id': UID, 'type': 'private'}, text='ok')
        return True

    async def stream_content(self, *args, **kwargs):
        yield b''


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api = SimpleNamespace(call=AsyncMock(side_effect=self.response))
        self.session = FakeSession()
        self.bot = Bot('123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ123456789', session=self.session)
        self.app = App(self.api, self.bot)
        async def instant(uid, operation, **kwargs):
            return await operation(**kwargs)
        self.app.send = instant
        self.dispatcher = Dispatcher()
        self.dispatcher.include_router(self.app.router)

    async def response(self, method, path, uid=None, **kwargs):
        if path == '/access':
            return {'activated': True}
        if path.endswith('/delivery'):
            return {'send': True, 'claim': 'a'*32, 'size_bytes': 4, 'local_uri': 'file:///data/ytdlp/jobs/abc123def4/track.mp4'} if method == 'POST' else {'ok': True}
        return {'jobs': []}

    async def file_response(self, method, path, uid=None, **kwargs):
        if path.endswith('/delivery'):
            return await self.response(method, path, uid, **kwargs)
        if '/links/' in path:
            return {'url': 'https://example.com/signed'}
        return self.file_job

    async def event(self, value, uid=UID, chat_type='private'):
        update = Update(update_id=1, message={'message_id': 1, 'date': 0,
            'chat': {'id': uid, 'type': chat_type}, 'from': {'id': uid, 'is_bot': False, 'first_name': 'Test'}, 'text': value})
        await self.dispatcher.feed_update(self.bot, update)

    async def callback(self, value):
        update = Update(update_id=2, callback_query={'id': 'test', 'chat_instance': 'test',
            'from': {'id': UID, 'is_bot': False, 'first_name': 'Test'}, 'data': value,
            'message': {'message_id': 5, 'date': 0, 'chat': {'id': UID, 'type': 'private'}}})
        await self.dispatcher.feed_update(self.bot, update)

    async def test_start_help_status_myjobs(self):
        for command in ('/start', '/help', '/status', '/myjobs'):
            await self.event(command)
        self.assertEqual(len(self.session.calls), 4)
        self.assertIn('BOX4ONE', self.session.calls[0].text)
        self.assertIn('нет заданий', self.session.calls[-1].text)

    async def test_help_describes_configured_limits_and_retention(self):
        with patch.dict(os.environ, {'MAX_JOB_GB': '3.5', 'JOB_TTL_MINUTES': '45',
            'TELEGRAM_LINK_TTL_SECONDS': '180', 'VIDEO_PLAYLIST_LIMIT': '12',
            'AUDIO_PLAYLIST_LIMIT': '24', 'TELEGRAM_HISTORY_LIMIT': '10',
            'MAX_ACTIVE_JOBS_PER_USER': '1'}):
            message = help_text(10000000)
        for expected in ('3.5ГБ', '45 мин', 'не дольше срока хранения', '12 видео', '24 аудиофайлов',
                         'последние 10', 'до 1', '10 МБ', 'ZIP', 'временные файлы'):
            self.assertIn(expected, message)
        await self.event('/help')
        self.assertEqual(self.session.calls[-1].text, self.app.help)

    async def test_size_and_playlist_failures_explain_limits(self):
        for reason in ('job_size_limit', 'playlist_limit'):
            message = text(dict(JOB, status='failed', failure_reason=reason))
            self.assertIn('Превышен лимит', message)
            self.assertIn('/help', message)
            self.assertNotIn('другую ссылку', message)

    async def test_private_chats_and_public_start(self):
        await self.event('/start', chat_type='group')
        self.assertEqual(self.session.calls, [])
        self.api.call.side_effect = None
        self.api.call.return_value = {'activated': False}
        await self.event('/start', uid=99)
        self.assertIn('кодовое слово', self.session.calls[-1].text)
        self.assertNotIn('test-activation-code', self.session.calls[-1].text)

    async def test_message_limit(self):
        await self.event('x' * 2049)
        self.assertIn('2048', self.session.calls[-1].text)
        self.api.call.assert_not_awaited()

    async def test_url_and_format_buttons(self):
        self.api.call.side_effect = [{'activated': True}, {'jobs': []}, {'draft_id': 'a' * 32}]
        await self.event('https://example.com/video')
        buttons = self.session.calls[-1].reply_markup.inline_keyboard
        self.assertEqual(len(buttons), 5)
        self.assertIn('a128', buttons[-1][0].callback_data)

    async def test_choice_calls_backend_and_edits_existing_message(self):
        self.api.call.side_effect = [dict(JOB), {'ok': True}]
        await self.callback('new:' + 'a' * 32 + ':v720')
        args = self.api.call.await_args_list[0]
        self.assertEqual(args.args[:2], ('POST', '/jobs'))
        self.assertEqual(args.kwargs['json']['message_id'], 5)
        self.assertEqual(self.session.calls[1].__api_method__, 'editMessageText')

    async def test_backend_errors_are_safe(self):
        self.api.call.side_effect = APIError(403)
        await self.event('/start')
        self.assertEqual(self.session.calls[-1].text, 'Доступ запрещён.')
        self.api.call.side_effect = APIError(503)
        with self.assertRaises(APIError):
            await self.event('/status')

    async def test_unchanged_progress_sends_nothing(self):
        job = dict(JOB); job['last_text'] = text(job)
        await self.app.update(UID, job)
        self.assertEqual(self.session.calls, [])

    async def test_terminal_statuses_persist_notification(self):
        for state in ('completed', 'failed', 'expired'):
            await self.app.update(UID, dict(JOB, status=state))
            self.assertTrue(self.api.call.await_args.kwargs['json']['terminal'])
            self.assertIn(state, STATUSES)

    async def test_small_upload_and_large_link(self):
        file = dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video')
        self.file_job = dict(JOB, status='completed', files=[file])
        self.api.call.side_effect = self.file_response
        await self.callback('file:abc123def4:1')
        self.assertEqual(self.session.calls[-1].__api_method__, 'sendVideo')
        self.assertTrue(self.session.calls[-1].supports_streaming)
        self.assertIsInstance(self.session.calls[-1].video, BackendFile)
        self.file_job = dict(JOB, status='completed', files=[dict(file, size_bytes=50000000)])
        await self.callback('file:abc123def4:1')
        self.assertEqual(self.session.calls[-1].reply_markup.inline_keyboard[0][0].url, 'https://example.com/signed')

    async def test_audio_uses_music_player(self):
        for filename in ('track.mp3', 'track.M4A'):
            with self.subTest(filename=filename):
                file = dict(file_id=1, filename=filename, size_bytes=4, media_type='audio')
                self.file_job = dict(JOB, status='completed', files=[file])
                self.api.call.side_effect = self.file_response
                await self.callback('file:abc123def4:1')
                self.assertEqual(self.session.calls[-1].__api_method__, 'sendAudio')
                self.assertIsInstance(self.session.calls[-1].audio, BackendFile)

    async def test_video_preserves_display_dimensions(self):
        for width, height in [(640, 360), (854, 480), (1080, 1920)]:
            with self.subTest(width=width, height=height):
                file = dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video',
                            width=width, height=height)
                self.file_job = dict(JOB, status='completed', files=[file])
                self.api.call.side_effect = self.file_response
                await self.callback('file:abc123def4:1')
                sent = self.session.calls[-1]
                self.assertEqual((sent.width, sent.height), (width, height))

    async def test_unsupported_or_unknown_media_uses_document(self):
        for media_type, filename in [('video', 'video.webm'), ('audio', 'track.flac'),
                                     (None, 'unknown.mp4'), ('audio', 'mismatch.mp4')]:
            with self.subTest(media_type=media_type, filename=filename):
                file = dict(file_id=1, filename=filename, size_bytes=4, media_type=media_type)
                self.file_job = dict(JOB, status='completed', files=[file])
                self.api.call.side_effect = self.file_response
                await self.callback('file:abc123def4:1')
                self.assertEqual(self.session.calls[-1].__api_method__, 'sendDocument')
                self.assertIsInstance(self.session.calls[-1].document, BackendFile)

    async def test_telegram_connection_loss_leaves_notification_pending(self):
        method = SendMessage(chat_id=UID, text='test')
        self.app.send = AsyncMock(side_effect=TelegramNetworkError(method=method, message='connection lost'))
        with self.assertRaises(TelegramNetworkError):
            await self.app.update(UID, dict(JOB, status='completed'))
        self.api.call.assert_not_awaited()

    async def test_already_edited_message_recovers_notification_after_restart(self):
        from aiogram.exceptions import TelegramBadRequest
        method = SendMessage(chat_id=UID, text='test')
        self.app.send = AsyncMock(side_effect=TelegramBadRequest(method=method, message='message is not modified'))
        await self.app.update(UID, dict(JOB, status='completed'))
        self.assertTrue(self.api.call.await_args.kwargs['json']['terminal'])
        self.assertEqual(self.api.call.await_args.kwargs['json']['message_id'], 5)

    async def test_rate_limit_retry(self):
        app = App(self.api, self.bot)
        method = SendMessage(chat_id=UID, text='test')
        operation = AsyncMock(side_effect=[TelegramRetryAfter(method=method, message='retry', retry_after=1), True])
        with patch('telegram_bot.bot.asyncio.sleep', new_callable=AsyncMock) as sleep:
            self.assertTrue(await app.send(UID, operation))
            self.assertEqual(operation.await_count, 2)
            self.assertTrue(any(c.args == (2,) for c in sleep.await_args_list))

    async def test_api_connection_loss_sanitized(self):
        api = API()
        await api.client.aclose()
        async def fail(request):
            raise httpx.ConnectError('sensitive backend details', request=request)
        api.client = httpx.AsyncClient(base_url='http://backend:8000', transport=httpx.MockTransport(fail))
        try:
            with self.assertRaises(APIError) as ctx:
                await api.call('GET', '/jobs', UID)
            self.assertEqual(ctx.exception.status, 503)
            self.assertNotIn('sensitive', ctx.exception.text)
        finally:
            await api.client.aclose()

    async def test_stream_upload_limit_enforced(self):
        api = SimpleNamespace(client=httpx.AsyncClient(base_url='http://backend:8000', transport=
            httpx.MockTransport(lambda r: httpx.Response(200, content=b'12345678'))))
        upload = BackendFile(api, UID, JOB['job_code'], {'filename': 'x', 'file_id': 1}, 4)
        try:
            with self.assertRaises(APIError):
                async for _ in upload.read(self.bot):
                    pass
        finally:
            await api.client.aclose()


    async def test_local_upload_uses_path_for_51_and_101_mb_and_boundary(self):
        with patch.dict(os.environ, TELEGRAM_LOCAL_API_ENABLED='true'):
            self.app.local = True
            self.app.limit = 2000000000
            for size in (51000000, 101000000, 2000000000):
                self.file_job = dict(JOB, status='completed', files=[dict(file_id=1, filename='video.mp4', size_bytes=size, media_type='video')])
                self.api.call.side_effect = self.file_response
                await self.callback('file:abc123def4:1')
                self.assertEqual(self.session.calls[-1].video, 'file:///data/ytdlp/jobs/abc123def4/track.mp4')
            self.file_job['files'][0]['size_bytes'] = 2000000001
            await self.callback('file:abc123def4:1')
            self.assertIn('HTTPS', self.session.calls[-1].text)

    async def test_uncertain_delivery_and_local_api_failure_use_link(self):
        self.file_job = dict(JOB, status='completed', files=[dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video')])
        self.api.call.side_effect = self.file_response
        self.app.send = AsyncMock(side_effect=[TelegramNetworkError(method=SendDocument(chat_id=UID, document='x'), message='offline'), Message(message_id=5, date=0, chat={'id': UID, 'type': 'private'})])
        await self.callback('file:abc123def4:1')
        self.assertEqual(self.app.send.await_count, 2)
        self.assertIn('HTTPS', self.app.send.await_args.kwargs['text'])
        result = next(c for c in self.api.call.await_args_list if c.args[0] == 'PUT')
        self.assertEqual(result.kwargs['json']['state'], 'uncertain')

    async def test_no_duplicate_upload_after_restart(self):
        self.file_job = dict(JOB, status='completed', files=[dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video')])
        async def recorded(method, path, uid=None, **kwargs):
            if path.endswith('/delivery'):
                return {'send': False, 'state': 'sent'}
            return self.file_job
        self.api.call.side_effect = recorded
        await self.callback('file:abc123def4:1')
        self.assertFalse(any(c.__api_method__ == 'sendVideo' for c in self.session.calls))
        self.assertIn('уже отправлен', self.session.calls[-1].text)

    async def test_rate_limit_has_finite_attempts(self):
        app = App(self.api, self.bot)
        operation = AsyncMock(side_effect=TelegramRetryAfter(method=SendMessage(chat_id=UID, text='x'), message='retry', retry_after=1))
        with patch('telegram_bot.bot.asyncio.sleep', new_callable=AsyncMock):
            with self.assertRaises(TelegramRetryAfter):
                await app.send(UID, operation)
        self.assertEqual(operation.await_count, 3)

    async def test_session_timeouts_match_upload_budgets(self):
        token = '123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ123456789'
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN=token, TELEGRAM_LOCAL_API_ENABLED='false'):
            bot = make_bot()
            try:
                # Cloud: slow uploads near 49MB must not always fall back to links.
                self.assertEqual(bot.session.timeout, 300)
            finally:
                await bot.session.close()
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN=token, TELEGRAM_LOCAL_API_ENABLED='true',
                        TELEGRAM_LOCAL_API_URL='http://telegram-api:8081'):
            bot = make_bot()
            try:
                self.assertEqual(bot.session.timeout, 900)
            finally:
                await bot.session.close()

    async def test_delivery_confirmation_retries_transient_errors(self):
        file = dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video')
        self.file_job = dict(JOB, status='completed', files=[file])
        attempts = []

        async def call(method, path, uid=None, **kwargs):
            if path.endswith('/delivery') and method == 'POST':
                return {'send': True, 'claim': 'a' * 32, 'size_bytes': 4,
                        'local_uri': 'file:///data/ytdlp/jobs/abc123def4/track.mp4'}
            if method == 'PUT':
                attempts.append(1)
                if len(attempts) == 1:
                    raise APIError(503)
                if len(attempts) == 2:
                    raise APIError(429)
                return {'ok': True}
            if '/links/' in path:
                return {'url': 'https://example.com/signed'}
            return self.file_job

        self.api.call = AsyncMock(side_effect=call)
        with patch('telegram_bot.bot.asyncio.sleep', new_callable=AsyncMock) as sleep:
            await self.callback('file:abc123def4:1')
        self.assertEqual(len(attempts), 3)
        self.assertEqual([2 ** i for i in range(2)], [c.args[0] for c in sleep.await_args_list])
        # The file reached the user once; no duplicate upload and no link message.
        sent = [c.__api_method__ for c in self.session.calls]
        self.assertEqual(sent.count('sendVideo'), 1)
        self.assertNotIn('sendMessage', sent)

    async def test_delivery_confirmation_client_error_is_not_retried(self):
        file = dict(file_id=1, filename='video.mp4', size_bytes=4, media_type='video')
        self.file_job = dict(JOB, status='completed', files=[file])
        attempts = []

        async def call(method, path, uid=None, **kwargs):
            if path.endswith('/delivery') and method == 'POST':
                return {'send': True, 'claim': 'a' * 32, 'size_bytes': 4,
                        'local_uri': 'file:///data/ytdlp/jobs/abc123def4/track.mp4'}
            if method == 'PUT':
                attempts.append(1)
                raise APIError(404)
            if '/links/' in path:
                return {'url': 'https://example.com/signed'}
            return self.file_job

        self.api.call = AsyncMock(side_effect=call)
        with patch('telegram_bot.bot.asyncio.sleep', new_callable=AsyncMock) as sleep:
            await self.callback('file:abc123def4:1')
        self.assertEqual(len(attempts), 1)
        sleep.assert_not_awaited()
        # The upload itself succeeded, so the user still keeps the file.
        sent = [c.__api_method__ for c in self.session.calls]
        self.assertEqual(sent.count('sendVideo'), 1)
        self.assertNotIn('sendMessage', sent)

    async def test_update_marks_user_blocked(self):
        method = SendMessage(chat_id=UID, text='test')
        self.app.send = AsyncMock(side_effect=TelegramForbiddenError(method=method, message='bot was blocked'))
        with self.assertRaises(TelegramForbiddenError):
            await self.app.update(UID, dict(JOB, status='completed'))
        self.assertIn(UID, self.app.blocked)
        self.api.call.assert_not_awaited()

    async def test_notifications_skip_blocked_users_until_restart(self):
        job = dict(JOB, status='completed')
        self.app.update = AsyncMock(side_effect=TelegramForbiddenError(
            method=SendMessage(chat_id=UID, text='x'), message='bot was blocked'))

        async def pages(method, path, uid=None, params=None):
            if path == '/users':
                return {'users': [UID], 'next': None}
            return {'jobs': [job], 'next': None}

        self.api.call = AsyncMock(side_effect=pages)
        sleeps = AsyncMock(side_effect=[None, None, asyncio.CancelledError()])
        with patch('telegram_bot.bot.asyncio.sleep', sleeps):
            with self.assertRaises(asyncio.CancelledError):
                await self.app.notifications()
        self.assertIn(UID, self.app.blocked)
        # First cycle attempts the update, the next cycles skip the user.
        self.assertEqual(self.app.update.await_count, 1)
        self.assertEqual(self.app.update.await_args.args, (UID, job))


    async def test_local_endpoint_is_private_and_flag_controls_limit(self):
        from telegram_bot.bot import make_bot
        with patch.dict(os.environ, TELEGRAM_LOCAL_API_ENABLED='true', TELEGRAM_LOCAL_API_URL='http://telegram-api:8081', TELEGRAM_BOT_TOKEN='123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ123456789'):
            app = App(self.api, self.bot)
            self.assertEqual(app.limit, 2000000000)
            bot = make_bot()
            try:
                self.assertIn('http://telegram-api:8081/', bot.session.api.api_url(bot.token, 'getMe'))
            finally:
                await bot.session.close()
        with patch.dict(os.environ, TELEGRAM_LOCAL_API_ENABLED='true', TELEGRAM_LOCAL_API_URL='https://external.invalid'):
            with self.assertRaises(ValueError):
                make_bot()

    async def test_single_full_row_download_button_and_requested_help(self):
        from telegram_bot.bot import MENU
        self.assertEqual(len(MENU.keyboard[0]), 1)
        self.assertEqual(MENU.keyboard[0][0].text, '🍿 СКАЧАТЬ')
        await self.event('🍿 СКАЧАТЬ')
        self.assertEqual(self.session.calls[-1].reply_markup.keyboard[0][0].text, '🍿 СКАЧАТЬ')
        with patch.dict(os.environ, MAX_JOB_GB='8', JOB_TTL_MINUTES='60', MAX_ACTIVE_JOBS_PER_USER='1'):
            help = help_text(2000000000)
        for expected in ('8ГБ', '60 мин', 'до 1.', '2000 МБ', '50 видео', '100 аудиофайлов', 'последние 10', 'не дольше срока хранения'):
            self.assertIn(expected, help)
        self.assertNotIn('600', help)
