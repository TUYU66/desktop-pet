"""Wake control, speech buffering, and music reporting through production ingress."""
import asyncio
import json
import queue
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from core.providers.asr.base import ASRProviderBase
from core.providers.tts.base import TTSProviderBase
from core.providers.tts.dto.dto import TTSMessageDTO, SentenceType, ContentType


class Asr(ASRProviderBase):
    async def speech_to_text(self, *args, **kwargs):
        return '', None


class VoiceDuplicateTests(unittest.IsolatedAsyncioTestCase):
    def connection(self):
        return NS(input_generation=1, session_id='session', audio_format='opus',
                  stop_event=threading.Event(), standby=False, features={'asr_status': True},
                  websocket=NS(send=AsyncMock()), config={}, max_output_size=0,
                  chat_lock=threading.Lock(), logger=Mock())

    async def recognize(self, conn, text):
        provider = Asr()
        provider.speech_to_text_wrapper = AsyncMock(return_value=(text, None))
        await provider.handle_voice_stop(conn, [b'audio'])

    async def test_wake_echo_is_consumed_once_without_interrupting_greeting(self):
        conn = self.connection()
        conn.pending_wake_echo = ('小兰小兰', time.monotonic(), conn.session_id)
        with patch('core.providers.asr.base.startToChat', new_callable=AsyncMock) as route, \
                patch('core.providers.asr.base.enqueue_asr_report') as report:
            await self.recognize(conn, '小兰小兰。')
            route.assert_not_awaited()
            report.assert_not_called()
            self.assertEqual('done', json.loads(conn.websocket.send.await_args.args[0])['state'])
            await self.recognize(conn, '小兰小兰。')
            route.assert_awaited_once()
            report.assert_called_once()

    async def test_first_real_question_and_later_repetition_are_preserved(self):
        for text, age, session in [('小兰小兰，今天天气怎么样？', 0, 'session'),
                                   ('小兰小兰。', 9, 'session'),
                                   ('小兰小兰。', 0, 'previous')]:
            with self.subTest(text=text, age=age, session=session):
                conn = self.connection()
                conn.pending_wake_echo = ('小兰小兰', time.monotonic() - age, session)
                with patch('core.providers.asr.base.startToChat', new_callable=AsyncMock) as route, \
                        patch('core.providers.asr.base.enqueue_asr_report') as report:
                    await self.recognize(conn, text)
                    route.assert_awaited_once_with(conn, text)
                    report.assert_called_once()

    async def test_pause_has_one_report_per_recognition_even_when_repeated(self):
        conn = self.connection()
        conn.local_music = NS(state='paused', command=AsyncMock(return_value={}))
        with patch('core.providers.asr.base.enqueue_asr_report') as ingress_report, \
                patch('core.reporting.chat_reports.enqueue_asr_report') as music_report, \
                patch('core.music.conversation.pause_for_chat', new_callable=AsyncMock), \
                patch('core.music.conversation.say', new_callable=AsyncMock), \
                patch('core.handle.receiveAudioHandle.send_stt_message', new_callable=AsyncMock):
            await self.recognize(conn, '暂停播放。')
            await self.recognize(conn, '暂停播放。')
            self.assertEqual(2, ingress_report.call_count)
            self.assertEqual(2, conn.local_music.command.await_count)
            music_report.assert_not_called()

    async def test_web_music_still_reports(self):
        from core.music.conversation import handle_input
        conn = self.connection()
        conn.local_music = NS(state='paused', command=AsyncMock(return_value={}))
        with patch('core.reporting.chat_reports.enqueue_asr_report') as report, \
                patch('core.music.conversation.pause_for_chat', new_callable=AsyncMock), \
                patch('core.music.conversation.say', new_callable=AsyncMock):
            handled, _ = await handle_input(conn, '暂停播放。', web=True)
            self.assertTrue(handled)
            report.assert_called_once_with(conn, '暂停播放。', [])

    async def test_device_detect_marks_custom_wake_before_asr(self):
        from core.handle.textHandler.listenMessageHandler import ListenTextMessageHandler
        conn = self.connection()
        conn.config = {'customWakeWord': '小兰小兰'}
        conn.reset_audio_states = Mock()
        with patch('core.music.pause_for_chat', new_callable=AsyncMock), \
                patch('core.handle.textHandler.listenMessageHandler.enqueue_asr_report') as report, \
                patch('core.handle.textHandler.listenMessageHandler.startToChat', new_callable=AsyncMock) as route, \
                patch('core.handle.textHandler.listenMessageHandler.say', new_callable=AsyncMock) as greet, \
                patch('core.providers.asr.base.startToChat', new_callable=AsyncMock) as asr_route, \
                patch('core.providers.asr.base.enqueue_asr_report') as asr_report:
            await ListenTextMessageHandler().handle(conn, {'state': 'detect', 'text': '小兰小兰'})
            self.assertEqual('小兰小兰', conn.pending_wake_echo[0])
            report.assert_called_once()
            await self.recognize(conn, '小兰小蓝。')
            asr_report.assert_not_called()
            asr_route.assert_not_awaited()
            route.assert_not_awaited()
            from unittest.mock import ANY
            greet.assert_awaited_once_with(conn, '我在，你说。', standby=False, sentence_id=ANY, count_turn=False)

    async def test_music_mode_detect_offers_to_find_a_song_without_active_playback(self):
        from core.handle.textHandler.listenMessageHandler import ListenTextMessageHandler

        for player, style, expected in (
            (None, 'calm', '我在。想找歌，还是放歌单？'),
            (NS(state='paused', cancel_preparation=AsyncMock()), 'witty', '听着呢。想找一首，还是让歌单先上场？'),
        ):
            with self.subTest(player=player):
                conn = self.connection()
                conn.config = {'customWakeWord': '小兰小兰', 'activeRole': 'pet', 'roles': [{'id': 'pet', 'style': style}]}
                conn.reset_audio_states = Mock()
                conn.tts = NS(tts_text_queue=queue.Queue())
                conn.server = NS(workspace_mode=NS(state={'mode': 'music'}))
                conn.local_music = player
                conn.report_enabled = False
                await ListenTextMessageHandler().handle(conn, {'state': 'detect', 'text': '小兰小兰'})
                self.assertEqual(conn.tts.tts_text_queue.qsize(), 3)
                greeting = list(conn.tts.tts_text_queue.queue)[1]
                self.assertEqual(greeting.content_detail, expected)
                self.assertFalse(conn.return_to_standby)

    async def test_music_interruption_keeps_mode_specific_wake_options(self):
        from core.conversation.workspace_mode import STUDY_WAKE_PROMPT
        from core.handle.textHandler.abortMessageHandler import AbortTextMessageHandler
        from core.handle.textHandler.listenMessageHandler import ListenTextMessageHandler
        for mode, state, expected in (
            ('study', 'playing', STUDY_WAKE_PROMPT),
            ('music', 'playing', '想暂停、继续播放，还是切换歌曲？'),
            ('music', 'loading', '我在。想找首歌，还是放个歌单？'),
            ('music', 'paused', '我在。想找首歌，还是放个歌单？'),
        ):
            with self.subTest(mode=mode, state=state):
                conn = self.connection()
                conn.config = {'customWakeWord': '小兰小兰'}
                conn.reset_audio_states = Mock()
                conn.tts = NS(tts_text_queue=queue.Queue())
                conn.server = NS(workspace_mode=NS(state={'mode': mode}))
                conn.local_music = NS(state=state)

                async def pause(conn):
                    conn.local_music.state = 'paused'

                with patch('core.handle.textHandler.abortMessageHandler.handleAbortMessage', side_effect=pause):
                    await AbortTextMessageHandler().handle(conn, {'reason': 'wake_word_detected'})
                greeting = list(conn.tts.tts_text_queue.queue)[1]
                self.assertEqual(expected, greeting.content_detail)
                self.assertFalse(conn.return_to_standby)
                await ListenTextMessageHandler().handle(conn, {'state': 'detect', 'text': '小兰小兰'})
                self.assertEqual('小兰小兰', conn.pending_wake_echo[0])
                self.assertEqual(3, conn.tts.tts_text_queue.qsize())

    async def test_voice_study_exit_speaks_once_and_accepts_next_utterance(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from core.conversation.workspace_mode import WorkspaceMode

        conn = self.connection()
        conn.config['customWakeWord'] = '小兰小兰'
        conn.tts = NS(tts_text_queue=queue.Queue())
        conn.client_is_speaking = False
        conn.report_enabled = conn.report_asr_enable = True
        conn.chat_history_conf = 1
        conn.report_queue = queue.Queue()
        with TemporaryDirectory() as directory:
            workspace = WorkspaceMode({'pet': conn}, Path(directory) / 'mode.json')
            conn.server = NS(workspace_mode=workspace)
            await workspace.select('study')
            await workspace.study('start')
            for text, expected, is_receipt in (
                ('切换标准模式', '切换后会暂停计时，确定要切到标准模式吗？', False),
                ('取消', '好，留在专注模式。', True),
                ('切换标准模式', '切换后会暂停计时，确定要切到标准模式吗？', False),
                ('确定', '已切换到标准模式，有事就叫我吧。', True),
            ):
                await self.recognize(conn, text)
                queued = [conn.tts.tts_text_queue.get_nowait() for _ in range(3)]
                self.assertTrue(conn.tts.tts_text_queue.empty())
                self.assertEqual(expected, queued[1].content_detail)
                self.assertEqual(is_receipt, queued[1].sentence_id in getattr(conn, 'service_sentences', ()))
                conn.client_is_speaking = False
                if text == '取消':
                    self.assertEqual('running', (await workspace.study())['status'])
            self.assertEqual('standard', workspace.state['mode'])
            self.assertEqual([1, 1, 4, 1, 1, 4], [report[0] for report in conn.report_queue.queue])

    async def test_voice_changes_and_ends_chat_topics_with_spoken_feedback(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from core.conversation.workspace_mode import WorkspaceMode

        conn = self.connection()
        conn.config["customWakeWord"] = "小兰小兰"
        conn.tts = NS(tts_text_queue=queue.Queue())
        conn.dialogue = Mock()
        conn.client_is_speaking = False
        conn.report_enabled = conn.report_asr_enable = True
        conn.chat_history_conf = 1
        conn.report_queue = queue.Queue()

        def spoken():
            self.assertEqual(3, conn.tts.tts_text_queue.qsize())
            items = [conn.tts.tts_text_queue.get_nowait() for _ in range(3)]
            conn.client_is_speaking = False
            return items[1].content_detail

        with TemporaryDirectory() as directory:
            workspace = WorkspaceMode({"pet": conn}, Path(directory) / "mode.json")
            conn.server = NS(workspace_mode=workspace)
            await workspace.select("chat")
            await workspace.choose_topic("电影与书")
            with patch("core.conversation.workspace_mode.choice", return_value="旅行见闻") as choose:
                await self.recognize(conn, "小兰小兰，换个话题。")
                self.assertNotIn("电影与书", choose.call_args.args[0])
            self.assertEqual(workspace.snapshot()["topic"]["title"], "旅行见闻")
            self.assertTrue(conn.tts.tts_text_queue.empty())
            await workspace._deliver_chat_announcement()
            self.assertEqual(spoken(), "好，换个话题。聊聊旅行。你想起的第一个地方是哪里？")

            await self.recognize(conn, "换个话题，聊聊阳台种花。")
            await workspace._deliver_chat_announcement()
            self.assertEqual(workspace.snapshot()["topic"]["title"], "阳台种花")
            self.assertEqual(spoken(), "好，换个话题。那就聊「阳台种花」。你想从哪里说起？")

            await self.recognize(conn, "把话题换成阳台种花。")
            self.assertEqual(spoken(), "现在就在聊「阳台种花」，可以接着说。")
            self.assertIsNone(workspace.pending_chat_opening)

            await self.recognize(conn, "结束这个话题。")
            await workspace._deliver_chat_announcement()
            snapshot = workspace.snapshot()
            self.assertEqual((snapshot["mode"], snapshot["topic"], snapshot["chatSince"]), ("chat", None, 0))
            self.assertEqual(spoken(), "好，这次闲聊就到这里。")

            await self.recognize(conn, "结束闲聊。")
            self.assertEqual(spoken(), "这次闲聊已经结束了。")
            self.assertFalse(await workspace._deliver_chat_announcement())
            self.assertEqual(workspace.state["chatSince"], 0)


class TtsBatchTests(unittest.TestCase):
    def provider(self):
        class Tts(TTSProviderBase):
            async def text_to_speak(self, text, path):
                return None
        provider = Tts({}, True)
        provider.conn = NS(config={})
        return provider

    def message(self, text='', sentence='s', kind=SentenceType.MIDDLE, content=ContentType.TEXT):
        return TTSMessageDTO(sentence, kind, content, text)

    def test_queued_clauses_merge_but_end_file_and_new_turn_keep_order(self):
        for boundary in [self.message(kind=SentenceType.LAST),
                         self.message(content=ContentType.FILE),
                         self.message(sentence='new', kind=SentenceType.FIRST)]:
            provider = self.provider()
            provider.tts_text_queue.put(self.message('后续内容。'))
            provider.tts_text_queue.put(boundary)
            tail = self.message('边界后内容。')
            provider.tts_text_queue.put(tail)
            self.assertIs(boundary, provider._collect_queued_text('s'))
            self.assertEqual(['后续内容。'], provider.tts_text_buff)
            self.assertIs(tail, provider.tts_text_queue.get_nowait())

    def test_opening_stays_short_and_available_following_clauses_share_request(self):
        provider = self.provider()
        clauses = ['这是已经准备好的第一段语音内容。',
                   '这是已经准备好的第二段语音内容。',
                   '这是已经准备好的第三段语音内容。']
        provider.tts_text_buff = clauses
        first = provider._get_segment_text()
        self.assertIn('第一段', first)
        self.assertNotIn('第二段', first)
        following = provider._get_segment_text()
        self.assertIn('第二段', following)
        self.assertIn('第三段', following)
        self.assertEqual(sum(map(len, clauses)), provider.processed_chars)

    def test_coalescing_is_bounded_and_does_not_wait_for_text(self):
        provider = self.provider()
        self.assertIsNone(provider._collect_queued_text('s'))
        for _ in range(20):
            provider.tts_text_queue.put(self.message('x' * 40))
        self.assertIsNone(provider._collect_queued_text('s'))
        self.assertEqual(240, len(''.join(provider.tts_text_buff)))
        self.assertEqual(14, provider.tts_text_queue.qsize())

    def test_text_worker_merges_arrivals_during_synthesis_and_keeps_last(self):
        provider = self.provider()
        provider.conn = NS(config={}, sentence_id='s', client_abort=False,
                           stop_event=threading.Event())
        provider.tts_text_queue.put(self.message(kind=SentenceType.FIRST, content=ContentType.ACTION))
        provider.tts_text_queue.put(self.message('这是第一段已经准备好的语音内容。'))
        spoken = []
        def synthesize(text, **kwargs):
            spoken.append(text)
            if len(spoken) == 1:
                provider.tts_text_queue.put(self.message('这是第二段已经准备好的语音内容。'))
                provider.tts_text_queue.put(self.message('这是第三段已经准备好的语音内容。'))
                provider.tts_text_queue.put(self.message(kind=SentenceType.LAST, content=ContentType.ACTION))
        provider.to_tts_stream = synthesize
        original_put = provider.tts_audio_queue.put
        def output(message):
            original_put(message)
            if message[0] == SentenceType.LAST:
                provider.conn.stop_event.set()
        provider.tts_audio_queue.put = output
        worker = threading.Thread(target=provider.tts_text_priority_thread, daemon=True)
        worker.start()
        worker.join(timeout=2)
        provider.conn.stop_event.set()
        self.assertFalse(worker.is_alive())
        self.assertEqual(2, len(spoken))
        self.assertIn('第二段', spoken[1])
        self.assertIn('第三段', spoken[1])
        self.assertEqual(SentenceType.LAST, provider.tts_audio_queue.get_nowait()[0])
        self.assertTrue(provider.tts_text_queue.empty())

    def test_long_tail_without_punctuation_is_not_sent_in_one_request(self):
        provider = self.provider()
        provider.tts_text_buff = ['这样做能省下很多不必要的等待' * 14]
        provider.to_tts_stream = Mock()

        provider._process_remaining_text_stream()

        chunks = [call.args[0] for call in provider.to_tts_stream.call_args_list]
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 80 for chunk in chunks))
        self.assertEqual(''.join(provider.tts_text_buff), ''.join(chunks))


class EdgeLookaheadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from core.providers.tts.edge import TTSProvider

        self.provider = TTSProvider({}, delete_audio_file=True)
        self.provider.conn = NS(
            config={'tts_incremental_decode': False}, audio_format='opus', sample_rate=24000,
            loop=asyncio.get_running_loop(), stop_event=threading.Event(), sentence_id='old',
            client_abort=False, input_generation=1,
        )
        self.provider.opus_encoder = Mock()
        self.first_started = asyncio.Event()
        self.next_started = asyncio.Event()
        self.release_first = asyncio.Event()
        self.first_cancelled = asyncio.Event()

        async def synthesize(text, filename):
            if text.startswith('开头'):
                self.first_started.set()
                try:
                    await self.release_first.wait()
                except asyncio.CancelledError:
                    self.first_cancelled.set()
                    raise
            elif text.startswith('接着'):
                self.next_started.set()
            return text.encode()

        self.provider.text_to_speak = synthesize
        encoder = patch('core.providers.tts.base.audio_bytes_to_data_stream',
                        side_effect=lambda audio, *, callback, **kwargs: callback(audio))
        encoder.start()
        self.addCleanup(encoder.stop)
        self.worker = threading.Thread(target=self.provider.tts_text_priority_thread, daemon=True)
        self.worker.start()

    async def asyncTearDown(self):
        self.provider.conn.stop_event.set()
        self.enqueue(SentenceType.FIRST, sentence='wake-worker')
        await asyncio.to_thread(self.worker.join, 2)
        self.assertFalse(self.worker.is_alive())

    def enqueue(self, kind, text=None, sentence='old'):
        content = ContentType.TEXT if text is not None else ContentType.ACTION
        self.provider.tts_text_queue.put(TTSMessageDTO(sentence, kind, content, text))

    async def output(self):
        return await asyncio.to_thread(self.provider.tts_audio_queue.get, True, 2)

    async def test_slow_opening_does_not_block_next_synthesis_or_reorder_audio(self):
        self.provider._process_audio_file_stream = Mock(
            side_effect=lambda filename, *, callback: callback(b'cue')
        )
        self.enqueue(SentenceType.FIRST)
        self.enqueue(SentenceType.MIDDLE, '开头这句话先拿来测试小兰如何播报。')
        await asyncio.wait_for(self.first_started.wait(), 2)
        self.enqueue(SentenceType.MIDDLE, '接着详细回答应该讲清楚先做什么再做什么。')
        self.provider.tts_text_queue.put(
            TTSMessageDTO('old', SentenceType.MIDDLE, ContentType.FILE, content_file=__file__)
        )
        self.enqueue(SentenceType.LAST)

        await asyncio.wait_for(self.next_started.wait(), 2)
        self.assertTrue(self.provider.tts_audio_queue.empty())
        self.release_first.set()
        items = [await self.output() for _ in range(6)]

        self.assertEqual(
            [SentenceType.FIRST, SentenceType.MIDDLE, SentenceType.FIRST,
             SentenceType.MIDDLE, SentenceType.MIDDLE, SentenceType.LAST],
            [item[0] for item in items],
        )
        self.assertTrue(items[0][2].startswith('开头'))
        self.assertTrue(items[2][2].startswith('接着'))
        self.assertEqual([item[2].encode() for item in items[0:4:2]], [item[1] for item in items[1:4:2]])
        self.assertEqual(b'cue', items[4][1])

    async def test_opening_plays_before_more_text_or_last_arrives(self):
        self.enqueue(SentenceType.FIRST)
        self.enqueue(SentenceType.MIDDLE, '开头这句话先拿来测试小兰如何播报。')
        await asyncio.wait_for(self.first_started.wait(), 2)

        self.release_first.set()
        self.assertEqual(SentenceType.FIRST, (await self.output())[0])
        self.assertEqual(SentenceType.MIDDLE, (await self.output())[0])

    async def test_abort_discards_both_prepared_segments_even_before_sentence_id_changes(self):
        self.enqueue(SentenceType.FIRST)
        self.enqueue(SentenceType.MIDDLE, '开头这句话先拿来测试小兰如何播报。')
        await asyncio.wait_for(self.first_started.wait(), 2)
        self.enqueue(SentenceType.MIDDLE, '接着的话已经合成好了但不能在打断后播报。')
        await asyncio.wait_for(self.next_started.wait(), 2)

        self.provider.conn.input_generation += 1
        await asyncio.wait_for(self.first_cancelled.wait(), 2)
        self.assertTrue(self.provider.tts_audio_queue.empty())

        self.provider.conn.sentence_id = 'new'
        self.enqueue(SentenceType.FIRST, sentence='new')
        self.enqueue(SentenceType.MIDDLE, '好的。', sentence='new')
        self.enqueue(SentenceType.LAST, sentence='new')
        items = [await self.output() for _ in range(3)]
        self.assertEqual(['new'] * 3, [item[3] for item in items])
        self.assertEqual('好的', items[0][2])
