"""Recent Douyin ordinal follow-ups authorize one title-based Tavily lookup."""
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from core.news.followup import detail_search_query
from core.utils.dialogue import Dialogue, Message
from core.web_search.service import search, work_lookup


def connection(text='第二条详细讲讲'):
    dialogue = Dialogue()
    origin = Message(role='user', content='看看新闻热榜')
    dialogue.put(origin)
    dialogue.put(Message(role='user', content=text))
    return NS(server=NS(workspace_mode=NS(state={'mode': 'chat', 'revision': 1})), session_id='s', config={}, common_config={}, dialogue=dialogue,
              news_bulletin={'session': 's', 'savedAt': time.monotonic(), 'topicTurnId': origin.uniq_id, 'items': [
                  {'itemIndex': 1, 'source': '抖音', 'title': '第一条真实话题'},
                  {'itemIndex': 2, 'source': '抖音', 'title': '第二条真实话题'},
              ]})


class DetailFollowupTests(unittest.TestCase):
    def test_new_subject_does_not_reuse_news(self):
        for text in ('你刚才给的第二个学习方法详细讲讲', 'Python第二个参数是什么意思'):
            self.assertIsNone(detail_search_query(connection(text), text))

    def test_topic_switch_breaks_implicit_followup_but_explicit_return_works(self):
        conn = connection('推荐两个学习方法')
        conn.dialogue.put(Message(role='user', content='第二条详细讲讲'))
        self.assertIsNone(detail_search_query(conn, '第二条详细讲讲'))
        conn.dialogue.put(Message(role='user', content='刚才新闻第二条详细讲讲'))
        self.assertIn('第二条真实话题', detail_search_query(conn, '刚才新闻第二条详细讲讲'))

    def test_consecutive_news_followups_keep_the_topic(self):
        conn = connection()
        self.assertIsNotNone(detail_search_query(conn, '第二条详细讲讲'))
        conn.dialogue.put(Message(role='user', content='讲讲第一条'))
        self.assertIn('第一条真实话题', detail_search_query(conn, '讲讲第一条'))

    def test_ordinal_uses_original_title_without_refetching_rankings(self):
        for text in ('第二条', '讲讲第二条', '第二条是什么内容', '第2个详细说说',
                     '说一说第二条', '说一下第二条', '第二条展开说', '第二条具体一点'):
            with self.subTest(text=text):
                query = detail_search_query(connection(text), text)
                self.assertIn('第二条真实话题', query)
                self.assertNotIn('第一条真实话题', query)

    def test_unrelated_negated_ambiguous_and_unknown_choices_do_not_search(self):
        for text in ('第二条提醒取消', '不要搜索第二条', '第一条和第二条都讲讲',
                     '第五条详细讲讲', '今天好累', '我的第二条记忆是什么'):
            with self.subTest(text=text):
                self.assertIsNone(detail_search_query(connection(text), text))

    def test_expired_other_session_or_unknown_platform_is_not_used(self):
        for change in ('expired', 'session', 'platform'):
            conn = connection()
            if change == 'expired':
                conn.news_bulletin['savedAt'] -= 1801
            elif change == 'session':
                conn.news_bulletin['session'] = 'old'
            else:
                conn.news_bulletin['items'][1]['source'] = '未知来源'
            self.assertIsNone(detail_search_query(conn, '第二条详细讲讲'))

    def test_supported_platforms_and_aliases_use_their_actual_source(self):
        for source in ('哔哩哔哩', 'B站', '微博', '知乎', 'bilibili-hot-search', 'douyin'):
            conn = connection('说一说第二条')
            conn.news_bulletin['items'][1]['source'] = source
            query = detail_search_query(conn, '说一说第二条')
            self.assertIn('第二条真实话题', query)
            self.assertIn('哔哩哔哩' if source in ('哔哩哔哩', 'B站', 'bilibili-hot-search')
                          else '抖音' if source == 'douyin' else source, query)


class SearchAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_facts_keep_reference_date_and_distinguish_old_reports_from_events(self):
        from core.web_search.chat import prepare_lookup, reply_context, run_lookup
        from plugins_func.functions.web_search import web_search

        reference_date = '2026-11-25'
        for mode, question, query, via_fallback in (
            ('standard', '这款作品已经发售了吗？', '作品 发售状态', False),
            ('chat', '这个软件现在最新的稳定版是什么？', '软件 稳定版', True),
        ):
            with self.subTest(mode=mode):
                conn = connection(question)
                conn.server.workspace_mode.state['mode'] = mode
                conn.llm = NS(response_no_stream=Mock(return_value='无需检索' if via_fallback else f'时效：{query}'))
                items = [
                    {'title': '旧报道', 'publishedDate': '2025-05-04', 'excerpt': '尚未推出，预计以后发布。'},
                    {'title': '官方发布记录', 'publishedDate': '2026-10-29', 'excerpt': '现已正式发布。'},
                ]
                with patch('core.web_search.chat.evidence_date', return_value=reference_date), \
                        patch('core.web_search.service.evidence_date', return_value=reference_date), \
                        patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                              return_value={'searchStatus': 'ok', 'items': items}) as tavily:
                    result = await run_lookup(conn, prepare_lookup(conn, None))
                    if via_fallback:
                        self.assertTrue(result['allow_fallback'])
                        context = (await web_search(conn, f'时效：{query}')).result
                    else:
                        self.assertEqual(reference_date, result['asOf'])
                        context = reply_context(result)
                    tavily.assert_awaited_once()
                    payload_query = tavily.await_args.args[1]
                    self.assertTrue(payload_query.startswith(query))
                    self.assertIn('官方来源', payload_query)
                    self.assertNotIn('时效：', payload_query)
                    self.assertIn(reference_date, conn.llm.response_no_stream.call_args.args[1])
                    for expected in (reference_date, '2025-05-04', '2026-10-29', '官方发布记录',
                                     '预计日期已经过去也不足以证明事情如期发生', '明确说明无法确认'):
                        self.assertIn(expected, context)

    async def test_historical_query_preserves_the_date_and_empty_evidence_leaves_status_unconfirmed(self):
        from core.web_search.chat import prepare_lookup, reply_context, run_lookup

        query = '2021年6月 软件 当时稳定版 发布记录'
        conn = connection('2021年6月当时的稳定版是哪个？')
        conn.llm = NS(response_no_stream=Mock(return_value=query))
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'empty', 'items': []}) as tavily:
            result = await run_lookup(conn, prepare_lookup(conn, None))
        self.assertEqual(query, tavily.await_args.args[1])
        context = reply_context(result)
        self.assertIn('用户指定过去日期时按那个时间点判断', context)
        self.assertIn('不能据此断言一件事未发生或不存在', context)

    async def test_platform_list_uses_newsnow_and_content_uses_tavily_in_both_modes(self):
        from unittest.mock import Mock
        from core.web_search.chat import prepare_lookup, reply_context, run_lookup

        for mode in ('standard', 'chat'):
            with self.subTest(mode=mode):
                conn = connection('小兰小兰，抖音最近有哪些热点？')
                conn.config['customWakeWord'] = '小兰小兰'
                conn.server.workspace_mode.state['mode'] = mode
                conn.llm = NS(response_no_stream=Mock(return_value='近期 抖音 网络热梗 出处'))
                items = [{'title': '平台条目原名', 'source': '抖音'}]
                with patch('core.news.pipeline._hot', new_callable=AsyncMock, return_value=(items, [])) as hot, \
                        patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                              return_value={'searchStatus': 'ok', 'items': []}) as web:
                    result = await run_lookup(conn, prepare_lookup(conn, None))
                    self.assertEqual('newsnow', result['provider'])
                    self.assertEqual(['抖音'], hot.await_args.args[2])
                    self.assertIn('平台条目原名', reply_context(result))
                    conn.llm.response_no_stream.assert_not_called()
                    web.assert_not_awaited()

                    conn.dialogue.put(Message(role='user', content='第一条怎么回事？'))
                    result = await run_lookup(conn, prepare_lookup(conn, None))
                    self.assertEqual('ok', result['status'])
                    self.assertIn('平台条目原名', web.await_args.args[1])
                    conn.llm.response_no_stream.assert_not_called()

                    conn.dialogue.put(Message(role='user', content='最近抖音有什么热梗吗'))
                    result = await run_lookup(conn, prepare_lookup(conn, None))
                    self.assertEqual('ok', result['status'])
                    self.assertEqual('近期 抖音 网络热梗 出处', web.await_args.args[1])
                    hot.assert_awaited_once()
                    self.assertEqual(2, web.await_count)

    async def test_missing_platform_can_be_supplied_in_the_next_turn(self):
        from core.web_search.chat import prepare_lookup, reply_context, run_lookup

        conn = connection('给我看看今天热榜前五条')
        with patch('core.news.pipeline._hot', new_callable=AsyncMock, return_value=([], [])) as hot, \
                patch('core.web_search.service.search_evidence', new_callable=AsyncMock) as web:
            result = await run_lookup(conn, prepare_lookup(conn, None))
            self.assertEqual('platform_required', result['status'])
            self.assertIn('哪个平台', reply_context(result))
            hot.assert_not_awaited()

            conn.dialogue.put(Message(role='user', content='就看 B 站吧'))
            result = await run_lookup(conn, prepare_lookup(conn, None))
            self.assertEqual('empty', result['status'])
            self.assertEqual((['哔哩哔哩'], 24, 5), hot.await_args.args[2:5])
            self.assertIn('没有条目', reply_context(result))
            web.assert_not_awaited()

    def test_bulletin_arguments_distinguish_lists_from_subjects(self):
        from core.news.intent import bulletin_arguments

        self.assertEqual({'sources': ['微博', '哔哩哔哩'], 'count': 5},
                         bulletin_arguments('看看今天微博和 B 站的热榜前五条'))
        self.assertEqual({'sources': ['微博']}, bulletin_arguments('微博最近上了哪些热搜？'))
        for text in ('为什么微博改了热搜规则？', '抖音最近有哪些游戏热点', '查一下抖音热梗的来源',
                     '抖音热榜第一条怎么回事', '最近有什么热点', '抖音热榜是什么'):
            with self.subTest(text=text):
                self.assertIsNone(bulletin_arguments(text))

    async def test_standard_searches_automatically_and_only_once_per_turn(self):
        conn = connection('它什么时候发售？')
        conn.server.workspace_mode.state['mode'] = 'standard'
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': []}) as lookup:
            result = await search(conn, '游戏 官方发售日')
            self.assertEqual('ok', result['status'])
            self.assertEqual(result, await search(conn, '另一种搜索词'))
            lookup.assert_awaited_once()
            self.assertEqual('游戏 官方发售日', lookup.await_args.args[1])

    async def test_standard_explicit_request_or_decline(self):
        conn = connection('帮我查一下发售日')
        conn.server.workspace_mode.state['mode'] = 'standard'
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': []}) as lookup:
            self.assertEqual('ok', (await search(conn, '游戏 发售日'))['status'])
            conn.dialogue.put(Message(role='user', content='不用了'))
            self.assertEqual('skipped', (await search(conn, '游戏 发售日'))['status'])
            lookup.assert_awaited_once()

    def test_search_stream_hides_preamble_and_final_stock_phrase(self):
        from core.web_search.response import search_response_stream
        calls = [NS(function=NS(name='web_search'))]
        before = [('这个我还真得查一下，', None), ('别瞎说糊弄你', calls)]
        self.assertEqual([(None, calls)], list(search_response_stream(before, lambda: False)))
        after = [('我查', None), ('到了，这款游戏', None), ('支持中文。', None)]
        self.assertEqual([('这款游戏支持中文。', None)],
                         list(search_response_stream(after, lambda: False, after_search=True)))

    async def test_chat_searches_public_fact_using_context_before_reply(self):
        from unittest.mock import Mock
        from core.web_search.chat import prepare_lookup, run_lookup, reply_context
        conn = connection('最近有官方消息吗？')
        conn.server.workspace_mode.topic = {'title': '漫威电影'}
        conn.llm = NS(response_no_stream=Mock(return_value='复仇者联盟 电影近况'))
        prepared = prepare_lookup(conn, '用户喜欢漫威电影')
        prompt = conn.llm.response_no_stream.call_args.args[1]
        for phrase in ('最近有官方消息吗？', '看看新闻热榜', '漫威电影', '用户喜欢漫威电影'):
            self.assertIn(phrase, prompt)
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': [{'title': '影片官方公告'}]}) as lookup:
            data = await run_lookup(conn, prepared)
            self.assertIn('影片官方公告', reply_context(data))
            self.assertEqual(data, await run_lookup(conn, prepared))
            lookup.assert_awaited_once()
            self.assertEqual('复仇者联盟 电影近况', lookup.await_args.args[1])

    async def test_chat_skips_lookup_for_social_turns_and_unclear_subjects(self):
        from unittest.mock import Mock
        from core.web_search.chat import prepare_lookup, run_lookup, reply_context
        conn = connection('你好')
        conn.llm = NS(response_no_stream=Mock(return_value='无需检索'))
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': []}) as lookup:
            self.assertEqual('skipped', (await run_lookup(conn, prepare_lookup(conn, '')))['status'])
            conn.llm.response_no_stream.assert_not_called()
            for text in ('我心烦，才想找点事做', '不想说了，陪我坐会儿', '你知道同名的那首《晴天》吗？'):
                conn.dialogue.put(Message(role='user', content=text))
                result = await run_lookup(conn, prepare_lookup(conn, ''))
                self.assertEqual('skipped', result['status'])
                self.assertIn('只问一个', reply_context(result))
            conn.dialogue.put(Message(role='user', content='周杰伦的《晴天》是哪年发行的？'))
            conn.llm.response_no_stream.return_value = '周杰伦 晴天 发行日期 官方'
            self.assertEqual('ok', (await run_lookup(conn, prepare_lookup(conn, '')))['status'])
            self.assertEqual('周杰伦 晴天 发行日期 官方', lookup.await_args.args[1])
            lookup.assert_awaited_once()

    async def test_both_modes_respect_offline_and_mode_change_during_rewrite(self):
        from unittest.mock import Mock
        from core.web_search.chat import prepare_lookup, run_lookup
        for mode, target in (('chat', 'standard'), ('standard', 'chat')):
            with self.subTest(mode=mode):
                conn = connection('不要联网，聊聊复联五原定剧情')
                conn.server.workspace_mode.state['mode'] = mode
                conn.llm = NS(response_no_stream=Mock(return_value='电影'))
                with patch('core.web_search.service.search_evidence', new_callable=AsyncMock) as lookup:
                    self.assertEqual('skipped', (await run_lookup(conn, prepare_lookup(conn, '')))['status'])
                    conn.dialogue.put(Message(role='user', content='算了。'))
                    self.assertEqual('skipped', (await run_lookup(conn, prepare_lookup(conn, '')))['status'])
                    conn.llm.response_no_stream.assert_not_called()
                    conn.dialogue.put(Message(role='user', content='复联五原定剧情呢'))
                    pending = prepare_lookup(conn, '')
                    conn.server.workspace_mode.state.update(mode=target, revision=2)
                    self.assertEqual('superseded', (await run_lookup(conn, pending))['status'])
                    lookup.assert_not_awaited()

    async def test_bulletin_is_bound_to_fetching_user_turn(self):
        from core.news.pipeline import run
        conn = connection('看看新闻')
        origin = conn.dialogue.dialogue[-1].uniq_id
        with patch('core.news.pipeline._hot', new_callable=AsyncMock,
                   return_value=([{'source': '抖音', 'title': '新话题'}], [])):
            result = await run(conn, {'sources': ['抖音']})
        self.assertEqual('ok', result['status'])
        self.assertEqual(origin, conn.news_bulletin['topicTurnId'])
        conn.dialogue.put(Message(role='user', content='讲讲第一条'))
        self.assertIn('新话题', detail_search_query(conn, '讲讲第一条'))

    async def test_late_bulletin_cannot_replace_topic_after_user_moves_on(self):
        from core.news.pipeline import run
        conn = connection('看看新闻')
        original = conn.news_bulletin
        async def delayed(*args):
            conn.dialogue.put(Message(role='user', content='教我Python'))
            return [{'source': '抖音', 'title': '迟到话题'}], []
        with patch('core.news.pipeline._hot', side_effect=delayed):
            result = await run(conn, {'sources': ['抖音']})
        self.assertEqual('superseded', result['status'])
        self.assertIs(original, conn.news_bulletin)

    async def test_screenshot_bilibili_followup_does_not_ask_for_permission(self):
        conn = connection('说一说第二条')
        conn.news_bulletin['items'][1].update(source='哔哩哔哩', title='影之刃零 最终预告')
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': []}) as lookup:
            result = await search(conn, '模型自行生成的查询')
        self.assertEqual('ok', result['status'])
        lookup.assert_awaited_once()
        query = lookup.await_args.args[1]
        self.assertIn('哔哩哔哩', query)
        self.assertIn('影之刃零 最终预告', query)

    async def test_detail_goes_directly_to_tavily_once_with_real_title(self):
        conn = connection()
        evidence = {'searchStatus': 'ok', 'items': [{'title': '查证资料', 'url': 'https://example.com'}]}
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value=evidence) as lookup:
            result = await search(conn, '模型猜测的标题')
            repeated = await search(conn, '又猜了一个标题')
        self.assertEqual('ok', result['status'])
        self.assertEqual(result, repeated)
        lookup.assert_awaited_once()
        self.assertIn('第二条真实话题', lookup.await_args.args[1])
        self.assertNotIn('模型猜测', lookup.await_args.args[1])

    async def test_small_talk_skips_web_lookup(self):
        conn = connection('今天心情怎么样')
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock) as lookup:
            result = await search(conn, '随意生成的搜索')
        self.assertEqual('skipped', result['status'])
        lookup.assert_not_awaited()

    async def test_public_fact_lookup_without_permission_prompt(self):
        conn = connection('我最近在玩影之刃0')
        query = work_lookup(conn.dialogue.dialogue[-1].content)
        self.assertEqual('影之刃0 游戏 开发商 玩法 官方资料', query)
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   return_value={'searchStatus': 'ok', 'items': [{'title': '游戏官方介绍'}]}) as lookup:
            result = await search(conn, query)
            self.assertEqual('ok', result['status'])
            self.assertEqual(result, await search(conn, query))
            lookup.assert_awaited_once()
            conn.dialogue.put(Message(role='user', content='它用的什么引擎？'))
            await search(conn, '影之刃0 游戏引擎')
            self.assertEqual(lookup.await_count, 2)

    async def test_user_can_decline_search(self):
        conn = connection('不要联网，聊聊《影之刃0》')
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock) as lookup:
            self.assertEqual('skipped', (await search(conn, '影之刃0'))['status'])
            lookup.assert_not_awaited()
        self.assertIsNone(work_lookup('我最近在玩手机'))
        self.assertIsNone(work_lookup('我最近在玩影之刃0，不要查'))

    async def test_failed_detail_search_does_not_prompt_or_duplicate_requests(self):
        conn = connection()
        with patch('core.web_search.service.search_evidence', new_callable=AsyncMock,
                   side_effect=TimeoutError) as lookup:
            result = await search(conn, '查第二条')
            self.assertEqual(result, await search(conn, '重试第二条'))
        self.assertEqual('failed', result['status'])
        lookup.assert_awaited_once()
