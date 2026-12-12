"""HTTP routing and session regression tests; no AI model or device required."""
import ast
import asyncio
import json
import queue
import unittest
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from core.api.chat_handler import ChatHandler
from core.conversation import engine as engine_module
from core.utils.dialogue import Dialogue, Message, saved_memory_recall_answer


class ChatSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_memory_schedule_uses_real_user_turn_not_internal_prompt(self):
        source = Path(__file__).resolve().parents[1] / "core" / "conversation" / "engine.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConversationEngine")
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_schedule_memory_save")
        namespace = {"asyncio": asyncio, "TAG": "test"}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
        dialogue = Dialogue()
        dialogue.put(Message(role="user", content="示例28岁", is_temporary=True))
        dialogue.put(Message(role="user", content="我养了两只猫"))
        actual = Message(role="user", content="我21岁大三了")
        dialogue.put(actual)
        dialogue.put(Message(role="user", content="工具次数已到上限", is_user_input=False))
        dialogue.put(Message(role="assistant", content="好的"))
        memory = SimpleNamespace(save_memory=AsyncMock())
        handler = SimpleNamespace(memory=memory, loop=asyncio.get_running_loop(), dialogue=dialogue, session_id="s", logger=Mock())
        namespace["_schedule_memory_save"](handler)
        await asyncio.sleep(0.02)
        self.assertIs(actual, memory.save_memory.call_args.args[0][0])
        self.assertEqual(["我养了两只猫"], [m.content for m in memory.save_memory.call_args.kwargs["user_context"]])

    async def test_saved_memory_recall_bypasses_llm_but_keeps_tts_and_history(self):
        import queue
        import uuid
        source = Path(__file__).resolve().parents[1] / "core" / "conversation" / "engine.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConversationEngine")
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_chat")
        namespace = {**vars(engine_module), "time": __import__("time"), "asyncio": asyncio, "uuid": uuid, "json": json, "TAG": "test", "Message": Message,
                     "saved_memory_recall_answer": saved_memory_recall_answer, "TTSMessageDTO": SimpleNamespace,
                     "SentenceType": SimpleNamespace(FIRST="first", MIDDLE="middle", LAST="last"),
                     "ContentType": SimpleNamespace(ACTION="action", TEXT="text"), "DIRECT_ANSWER_TOOL": engine_module.DIRECT_ANSWER_TOOL,
                     "textUtils": SimpleNamespace(get_emotion=AsyncMock(), EMOJI_MAP={})}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
        for intent, query, receipt in (
            ("function_call", "你记住了我什么", None), ("none", "你记住了我什么", None),
            ("function_call", "请记住我养了两只猫", "本次已确认保存：用户养了两只猫"),
            ("none", "请记住我养了两只猫", "本次已确认保存：用户养了两只猫"),
            ("none", "请记住我养了两只猫", "本次未确认成功：用户养了两只猫")):
            handler = SimpleNamespace(client_abort=False, session_id="s", dialogue=Dialogue(), logger=Mock(), config={},
                                      intent_type=intent, memory=SimpleNamespace(query_memory=AsyncMock(return_value="- 用户养了两只猫"),prepare_memory_feedback=AsyncMock(return_value=receipt)),
                                      loop=asyncio.get_running_loop(), llm=Mock(),
                                      func_handler=SimpleNamespace(get_functions=Mock(return_value=[])),
                                      tts=SimpleNamespace(tts_text_queue=queue.Queue(), store_tts_text=Mock()), _schedule_memory_save=Mock())
            handler.dialogue.put(Message(role="system", content="你会偷偷研究男友的编程书。"))
            result = await asyncio.wait_for(asyncio.to_thread(namespace["_chat"], handler, query), 3)
            self.assertTrue(result, str(handler.logger.bind.return_value.error.call_args))
            handler.llm.response.assert_not_called()
            handler.llm.response_with_functions.assert_not_called()
            self.assertIn("用户养了两只猫", handler.dialogue.dialogue[-1].content)
            self.assertNotIn("编程书", handler.dialogue.dialogue[-1].content)
            if receipt: self.assertEqual(receipt,handler.dialogue.dialogue[-1].content)
            queued = list(handler.tts.tts_text_queue.queue)
            self.assertEqual("first", queued[0].sentence_type)
            self.assertEqual("last", queued[-1].sentence_type)
            self.assertIn("用户养了两只猫", queued[1].content_detail)

    async def test_standard_and_chat_search_before_generating_movie_reply(self):
        import queue
        order = []
        async def lookup(config, words, request_id):
            order.append('search')
            self.assertEqual('复联五 康 原定故事 官方', words)
            return {'searchStatus': 'ok', 'items': [{'title': '模拟官方资料'}]}
        def reply(session, messages, functions):
            order.append('reply')
            self.assertIn('模拟官方资料', str(messages))
            self.assertTrue({'web_search', 'get_news_from_newsnow'}.isdisjoint(
                t['function']['name'] for t in functions
            ))
            return iter([('完整剧情尚未公开。', None)])
        for mode in ('standard', 'chat'):
            with self.subTest(mode=mode):
                order.clear()
                conn = SimpleNamespace(client_abort=False, session_id='s', dialogue=Dialogue(), config={}, logger=Mock(),
                    server=SimpleNamespace(workspace_mode=SimpleNamespace(state={'mode':mode, 'revision':3}, topic=None)),
                    intent_type='function_call', memory=None, loop=asyncio.get_running_loop(),
                    llm=SimpleNamespace(response_with_functions=reply,
                                        response_no_stream=Mock(return_value='复联五 康 原定故事 官方')),
                    func_handler=SimpleNamespace(get_functions=lambda: [{'function':{'name':name}}
                                                 for name in ('web_search', 'get_news_from_newsnow', 'get_weather')]),
                    tts=SimpleNamespace(tts_text_queue=queue.Queue(), store_tts_text=Mock()), _schedule_memory_save=Mock())
                conn.dialogue.put(Message(role='system', content='自然聊天'))
                with patch('core.web_search.service.search_evidence', side_effect=lookup), \
                        patch('core.utils.textUtils.get_emotion', new_callable=AsyncMock):
                    result = await asyncio.to_thread(engine_module.ConversationEngine._chat, conn, '你知道复联五原来的故事路线吗')
                self.assertTrue(result, str(conn.logger.bind.return_value.error.call_args))
                self.assertEqual(['search', 'reply'], order)
                self.assertEqual('完整剧情尚未公开。', conn.dialogue.dialogue[-1].content)

    async def test_search_uses_complete_input_and_reply_can_search_once(self):
        from core.providers.tts.dto.dto import SentenceType
        from plugins_func.functions.web_search import DESCRIPTION, web_search

        question = '你可以给我说说最近玩家在gta6发现了什么彩蛋吗'
        direct = '最近玩家在gta6发现了什么彩蛋'
        offline = '别联网，按你知道的说说gta6彩蛋'
        lore = '你告诉我影之刃零的剧情'
        gta_keywords = 'GTA6 最近 玩家发现 彩蛋 来源'

        for mode in ('standard', 'chat'):
            for prefix, new_request, classification, expected in (
                ('', direct, gta_keywords, 'before_reply'),
                ('不用，', question, gta_keywords, 'before_reply'),
                ('不用，', lore, '影之刃零 剧情 官方设定', 'before_reply'),
                ('不用，', question, '无需检索', 'reply_fallback'),
                ('不用设提醒，', '帮我查一下GTA6彩蛋', '无需检索', 'reply_fallback'),
                ('不用，', offline, None, None),
                ('不用设提醒，', '不要帮我查，按你知道的说', None, None),
            ):
                with self.subTest(mode=mode, prefix=prefix, expected=expected):
                    order = []
                    original = prefix + new_request
                    words = classification if expected == 'before_reply' else gta_keywords
                    def tool_call(index, name, arguments):
                        return SimpleNamespace(index=index, id=f'tool-{index}', function=SimpleNamespace(
                            name=name, arguments=json.dumps(arguments, ensure_ascii=False)))

                    def decide(system, payload):
                        self.assertEqual(original, json.loads(payload)['当前输入'])
                        return classification

                    def reply(session, messages, functions=None):
                        names = [tool['function']['name'] for tool in functions or []]
                        self.assertNotIn('get_news_from_newsnow', names)
                        if expected == 'reply_fallback' and not order:
                            self.assertIn('web_search', names)
                            order.append('draft')
                            chunks = [('我也不知道，先帮你查。', None)]
                            calls = []
                            if mode == 'standard':
                                chunks.append((None, [tool_call(0, 'direct_answer', {'response': '没有确切消息。'})]))
                            for index in range(int(mode == 'standard'), 2):
                                calls.append(tool_call(index, 'web_search', {'query': words}))
                            return iter([*chunks, (None, calls)])
                        self.assertNotIn('web_search', names)
                        if expected:
                            self.assertIn('模拟出处', str(messages))
                        order.append('reply')
                        output = '公开资料里有一条玩家说法。'
                        return iter([(output, None)] if functions else [output])

                    async def lookup(config, query, request_id):
                        order.append('search')
                        self.assertEqual(words, query)
                        return {'searchStatus': 'ok', 'items': [{'title': '模拟出处'}]}

                    async def run_tool(conn, tool):
                        self.assertEqual('web_search', tool['name'])
                        return await web_search(conn, **json.loads(tool['arguments']))

                    conn = SimpleNamespace(client_abort=False, session_id='s', headers={'device-id': 'device'},
                        dialogue=Dialogue(), config={}, logger=Mock(), intent_type='function_call', report_enabled=False,
                        memory=None, loop=asyncio.get_running_loop(),
                        server=SimpleNamespace(workspace_mode=SimpleNamespace(state={'mode': mode, 'revision': 1}, topic=None)),
                        llm=SimpleNamespace(response_with_functions=reply, response=reply,
                                            response_json=Mock(return_value={'decision': 'decline'}),
                                            response_no_stream=Mock(side_effect=decide)),
                        func_handler=SimpleNamespace(get_functions=lambda: [DESCRIPTION],
                                                    handle_llm_function_call=AsyncMock(side_effect=run_tool)),
                        tts=SimpleNamespace(tts_text_queue=queue.Queue(), store_tts_text=Mock()), _schedule_memory_save=Mock())
                    conn.chat = lambda query, depth: engine_module.ConversationEngine._chat(conn, query, depth)
                    with patch('core.web_search.service.search_evidence', side_effect=lookup) as provider, \
                            patch('core.utils.textUtils.get_emotion', new_callable=AsyncMock):
                        result = await asyncio.to_thread(engine_module.ConversationEngine._chat, conn, original)

                    self.assertTrue(result, str(conn.logger.bind.return_value.error.call_args))
                    expected_order = ['draft', 'search', 'reply'] if expected == 'reply_fallback' else (
                        ['search', 'reply'] if expected else ['reply'])
                    self.assertEqual(expected_order, order)
                    self.assertEqual(int(bool(expected)), provider.await_count)
                    self.assertEqual(int(bool(expected)), conn.llm.response_no_stream.call_count)
                    conn.llm.response_json.assert_not_called()
                    self.assertEqual([original], [m.content for m in conn.dialogue.dialogue if m.role == 'user'])
                    spoken = [m.content_detail for m in conn.tts.tts_text_queue.queue if m.sentence_type == SentenceType.MIDDLE]
                    self.assertEqual(['公开资料里有一条玩家说法。'], spoken)

    async def test_quoted_chassis_command_cannot_reach_device_through_model(self):
        left_turn = 'self_chassis_turn_left'
        tool_call = SimpleNamespace(index=0, id='wrong-turn',
            function=SimpleNamespace(name=left_turn, arguments='{}'))

        def reply(session, messages, functions):
            self.assertNotIn(left_turn, [tool['function']['name'] for tool in functions])
            return iter([(None, [tool_call])])  # Even a fabricated call must be refused.

        device_call = AsyncMock()
        conn = SimpleNamespace(client_abort=False, session_id='s', dialogue=Dialogue(), config={}, logger=Mock(),
            intent_type='function_call', memory=None, loop=asyncio.get_running_loop(),
            llm=SimpleNamespace(response_with_functions=reply),
            func_handler=SimpleNamespace(get_functions=lambda: [{'function': {'name': left_turn}}],
                                        handle_llm_function_call=device_call),
            tts=SimpleNamespace(tts_text_queue=queue.Queue(), store_tts_text=Mock(), tts_one_sentence=Mock()),
            _schedule_memory_save=Mock())
        conn.dialogue.put(Message(role='system', content='自然聊天'))
        result = await asyncio.to_thread(engine_module.ConversationEngine._chat, conn, '他说「向左转」，我是在转述。')
        self.assertTrue(result, str(conn.logger.bind.return_value.error.call_args))
        device_call.assert_not_awaited()
        self.assertIn('我没有动', conn.dialogue.dialogue[-1].content)

    def request(self, body):
        return SimpleNamespace(remote='127.0.0.1',headers={'Service-Key':'xiaozhi-device'},json=AsyncMock(return_value=body))

    def connection(self):
        return SimpleNamespace(session_id='old',sentence_id='turn',stop_event=threading.Event(),
            config={},tts=object(),standby=True,conversation_awake=False,client_is_speaking=False,
            client_abort=False,chat_lock=threading.Lock(),executor=SimpleNamespace(submit=Mock()),
            switch_session=AsyncMock(),run_web_chat=Mock(),local_music=None,web_chat_tracking=None,logger=Mock())

    def setUp(self):
        auth_environment=patch.dict('os.environ',{'XIAOZHI_DEVICE_SERVICE_KEY':'xiaozhi-device'})
        auth_environment.start()
        self.addCleanup(auth_environment.stop)
        with patch("core.api.chat_handler.setup_logging", return_value=Mock()):
            self.api = ChatHandler({}, SimpleNamespace(device_handlers={}))

    async def test_unknown_device_does_not_fall_back_to_another_device(self):
        other = Mock()
        self.api.ws_server.device_handlers["other"] = other
        response = await self.api.handle_send(SimpleNamespace(remote='127.0.0.1', headers={'Service-Key':'xiaozhi-device'}, json=AsyncMock(
            return_value={"text": "hello", "deviceId": "offline"})))
        self.assertEqual(response.status, 404)
        other.executor.submit.assert_not_called()

    async def test_invalid_payloads_return_400(self):
        for body in ([], {"text": None}, {"text": "hi", "sessionId": 42}, {"text": " "}):
            response = await self.api.handle_send(SimpleNamespace(remote='127.0.0.1', headers={'Service-Key':'xiaozhi-device'}, json=AsyncMock(return_value=body)))
            self.assertEqual(response.status, 400)

    async def test_web_topic_selection_queues_an_opening_without_a_user_message(self):
        from core.conversation.workspace_mode import WorkspaceMode
        from core.transport.http_server import SimpleHttpServer

        conn = self.connection()
        conn.server = self.api.ws_server
        conn.server.device_handlers['device'] = conn
        conn.tts = SimpleNamespace(tts_text_queue=queue.Queue())
        conn.features = {'standby_connection': True}
        conn.dialogue = Dialogue()
        conn.websocket = SimpleNamespace(send=AsyncMock())
        conn.report_enabled = conn.report_asr_enable = True
        conn.chat_history_conf = 1
        conn.report_queue = queue.Queue()
        with TemporaryDirectory() as directory:
            workspace = conn.server.workspace_mode = WorkspaceMode(conn.server.device_handlers, Path(directory) / 'mode.json')
            http = SimpleNamespace(ws_server=conn.server)
            pref = await SimpleHttpServer.chat_topic(http, self.request({'autoChatTopic': True}))
            self.assertTrue(json.loads(pref.body)['data']['autoChatTopic'])
            await workspace.select('chat')
            revision = workspace.state['revision']
            result = await SimpleHttpServer.chat_topic(http, self.request({'title': '阳台种花', 'revision': revision}))
            self.assertEqual('阳台种花', json.loads(result.body)['data']['topic']['title'])

            response = await self.api.handle_send(self.request(
                {'text': '聊天主题：森林徒步', 'deviceId': 'device', 'requestId': 'legacy-topic'}
            ))
            self.assertEqual(200, response.status)
            record = self.api.requests['legacy-topic']
            await record.task
            self.assertEqual('server_done', record.status)
            self.assertEqual('森林徒步', workspace.topic['title'])
            conn.websocket.send.assert_not_awaited()
            await workspace._deliver_chat_announcement()

        self.assertTrue(conn.report_queue.empty())
        conn.executor.submit.assert_not_called()
        self.assertEqual(['assistant'], [item.role for item in conn.dialogue.dialogue])
        self.assertIn('森林徒步', conn.dialogue.dialogue[0].content)
        frames = [json.loads(call.args[0]) for call in conn.websocket.send.await_args_list]
        self.assertEqual(['tts'], [frame['type'] for frame in frames])
        self.assertTrue(frames[0]['listen_after'])
        self.assertEqual(3, conn.tts.tts_text_queue.qsize())
        opening = [conn.tts.tts_text_queue.get_nowait() for _ in range(3)]
        self.assertEqual({frames[0]['stream_id']}, {item.sentence_id for item in opening})
        self.assertEqual('已切换到闲聊模式。那就聊「森林徒步」。你想从哪里说起？', opening[1].content_detail)

    async def test_web_study_commands_speak_and_wait_for_the_bound_reply(self):
        from core.conversation.requests import response_progress
        from core.conversation.workspace_mode import WorkspaceMode
        from core.providers.tts.dto.dto import SentenceType

        conn = self.connection()
        conn.server = self.api.ws_server
        conn.server.device_handlers['device'] = conn
        conn.tts = SimpleNamespace(tts_text_queue=queue.Queue())
        conn.features = {'standby_connection': True}
        conn.report_enabled = conn.report_asr_enable = True
        conn.chat_history_conf = 1
        conn.report_queue = queue.Queue()
        conn.device_id = 'device'
        started = asyncio.Event()

        async def send(data):
            frame = json.loads(data)
            if frame['type'] == 'tts' and frame['state'] == 'start':
                started.set()

        conn.websocket = SimpleNamespace(send=AsyncMock(side_effect=send))
        with TemporaryDirectory() as directory:
            workspace = conn.server.workspace_mode = WorkspaceMode(conn.server.device_handlers, Path(directory) / 'mode.json')
            for i, (text, prompt, status, receipt) in enumerate((
                ('切到专注模式', '已切换到专注模式。准备好了就说“开始专注”。', 'server_done', True),
                ('继续学习', '当前专注状态无法执行此操作', 'failed', False),
                ('开始专注', '开始计时了。', 'server_done', True),
                ('暂停学习', '计时已暂停。', 'server_done', True),
                ('切换标准模式', '专注计时已暂停，确定要切到标准模式吗？', 'server_done', False),
                ('确定', '已切换到标准模式，有事就叫我吧。', 'server_done', True),
                ('回到专注模式', '回到专注模式了，计时还暂停着。准备好了就说“继续专注”。', 'server_done', True),
                ('继续专注', '接着计时了。', 'server_done', True),
                ('结束专注', '这段专注收工。好啦，可以歇口气了。', 'server_done', True),
            )):
                if text == '结束专注':
                    conn.config.update(activeRole='pet', roles=[{'id': 'pet', 'style': 'witty'}])
                started.clear()
                conn.websocket.send.reset_mock()
                key = f'study-{i}'
                response = await self.api.handle_send(self.request({'text': text, 'deviceId': 'device', 'requestId': key}))
                self.assertEqual(200, response.status)
                record = self.api.requests[key]
                await asyncio.wait_for(started.wait(), 2)
                queued = [conn.tts.tts_text_queue.get_nowait() for _ in range(3)]
                self.assertTrue(conn.tts.tts_text_queue.empty())
                self.assertEqual([SentenceType.FIRST, SentenceType.MIDDLE, SentenceType.LAST],
                                 [message.sentence_type for message in queued])
                self.assertEqual(prompt, queued[1].content_detail)
                self.assertTrue(all(message.sentence_id == record.sentence for message in queued))
                self.assertEqual('responding', record.status)
                self.assertEqual(receipt, record.sentence in getattr(conn, 'service_sentences', ()))
                frames = [json.loads(call.args[0]) for call in conn.websocket.send.await_args_list]
                self.assertEqual(['stt', 'tts'], [frame['type'] for frame in frames])
                self.assertFalse(frames[1]['listen_after'])
                if text in ('切换标准模式', '回到专注模式'):
                    self.assertEqual('study', workspace.state['mode'])
                    self.assertEqual('paused', (await workspace.study())['status'])

                response_progress(conn, record.sentence, finished=True)
                conn.client_is_speaking = False
                await asyncio.wait_for(record.task, 2)
                self.assertEqual((status, prompt), (record.status, record.message))
            self.assertEqual('ended', (await workspace.study())['status'])
            conn.executor.submit.assert_not_called()

    async def test_switch_finishes_before_message_is_submitted(self):
        handler=self.connection()
        observed=[]
        async def switch(session):
            handler.session_id=session
            observed.append(session)
        handler.switch_session=AsyncMock(side_effect=switch)
        def submit(*args):
            from concurrent.futures import Future
            self.assertEqual(['new'],observed)
            handler.chat_lock.release()
            future=Future(); future.set_result(True)
            return future
        handler.executor.submit.side_effect=submit
        self.api.ws_server.device_handlers['device']=handler
        self.api.await_reply=AsyncMock()
        with patch('core.music.conversation.handle_input',new=AsyncMock(return_value=(False,'hello'))), patch('core.music.pause_for_chat',new=AsyncMock()), patch('core.handle.sendAudioHandle.send_stt_message',new=AsyncMock()):
            response=await self.api.handle_send(self.request({'text':'hello','deviceId':'device','sessionId':'new'}))
            self.assertEqual(200,response.status)
            record=next(iter(self.api.requests.values()))
            await record.task
        handler.switch_session.assert_awaited_once_with('new')
        handler.executor.submit.assert_called_once()
        self.assertFalse(handler.conversation_awake)

    async def test_submit_failure_restores_listening_and_releases_turn(self):
        handler=self.connection()
        handler.executor.submit.side_effect=RuntimeError('executor closed')
        self.api.ws_server.device_handlers['device']=handler
        with patch('core.music.conversation.handle_input',new=AsyncMock(return_value=(False,'hello'))), patch('core.music.pause_for_chat',new=AsyncMock()), patch('core.handle.sendAudioHandle.send_stt_message',new=AsyncMock()):
            await self.api.handle_send(self.request({'text':'hello','deviceId':'device'}))
            record=next(iter(self.api.requests.values()))
            await record.task
        self.assertEqual('unknown',record.status)
        self.assertFalse(handler.chat_lock.locked())

    async def test_voice_start_helper_sends_start_after_display_text(self):
        # Use the production helper without loading unrelated audio/model dependencies.
        source = Path(__file__).resolve().parents[1] / "core" / "handle" / "sendAudioHandle.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        method = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "send_stt_message")
        async def send_tts(conn, state):
            await conn.websocket.send(json.dumps({"type": "tts", "state": state}))
        namespace = {"json": json, "send_tts_message": send_tts,
                     "textUtils": SimpleNamespace(get_string_no_punctuation_or_emoji=lambda text: text)}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
        conn = SimpleNamespace(config={}, session_id="s", websocket=SimpleNamespace(send=AsyncMock()), client_is_speaking=False)
        await namespace["send_stt_message"](conn, "hello")
        frames = [json.loads(call.args[0]) for call in conn.websocket.send.call_args_list]
        self.assertEqual([frame["type"] for frame in frames], ["stt"])
        self.assertFalse(conn.client_is_speaking)

    async def test_busy_turn_rejects_before_switching_session(self):
        handler=self.connection()
        handler.chat_lock.acquire()
        self.api.ws_server.device_handlers['device']=handler
        with patch('core.music.conversation.handle_input',new=AsyncMock(return_value=(False,'hello'))), patch('core.music.pause_for_chat',new=AsyncMock()):
            response=await self.api.handle_send(self.request({'text':'hello','deviceId':'device','sessionId':'new'}))
            self.assertEqual(200,response.status)
            record=next(iter(self.api.requests.values()))
            await record.task
        self.assertEqual('failed',record.status)
        handler.switch_session.assert_not_awaited()
        handler.executor.submit.assert_not_called()

    async def test_session_switch_keeps_role_memory_and_does_not_resummarize_history(self):
        # Execute the production method in isolation to avoid importing model runtimes.
        source = Path(__file__).resolve().parents[1] / "core" / "transport" / "connection.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConnectionHandler")
        method = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "switch_session")
        namespace = {"asyncio": asyncio, "Dialogue": Dialogue, "TAG": "test"}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
        memory = SimpleNamespace(save_memory=AsyncMock(), load_memory_from_db=AsyncMock(),
                                 short_memory="role memory", session_id="old")
        handler = SimpleNamespace(session_id="old", memory=memory,
                                  dialogue=SimpleNamespace(dialogue=[1, 2]), logger=Mock(), prompt="test")
        await asyncio.wait_for(namespace["switch_session"](handler, "new"), 1)
        self.assertEqual(handler.session_id, "new")
        self.assertEqual(memory.session_id, "new")
        self.assertEqual(memory.short_memory, "role memory")
        memory.save_memory.assert_not_awaited()
        memory.load_memory_from_db.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
