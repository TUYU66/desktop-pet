"""One public fact check per real user turn, shared by proactive and model-requested lookup."""
import copy
import json
import re
import time
import uuid
from datetime import datetime
from config.logger import setup_logging
from core.conversation.growth import LOCAL_TIME
from .provider import search_evidence

logger = setup_logging()
TAG = __name__
NO_SEARCH = re.compile(r'别(?:再)?(?:查|搜|联网|上网)|不(?:要|用|必|需要|允许).{0,8}(?:查|搜|联网|上网|核实)|离线回答|(?:do not|don.t)\s+(?:search|look up)', re.I)
SEARCH_DECLINE = re.compile(r'(?:算了|不用了?|不了|不需要|不要了?)[。！？!? ]*')
SMALL_TALK = re.compile(r'(?:你好|在吗|谢谢|晚安|今天心情怎么样|我(?:今天)?(?:好累|很开心|好难过))[。！？!?]*')
LOOKUP_MODES = frozenset({'standard', 'chat'})
LOOKUP_TOOL_NAMES = frozenset({'web_search', 'get_news_from_newsnow'})
CURRENT_FACT_PREFIX = re.compile(r'^时效\s*[：:]\s*')
PRIMARY_SOURCE_TERMS = ' 官方来源 最新状态'


def evidence_date():
    return datetime.now(LOCAL_TIME).date().isoformat()


def work_lookup(text):
    """Identify a named work in a conversational introduction, including ASR without book marks."""
    if isinstance(text, str) and text.startswith('{'):
        try:
            text = json.loads(text).get('content')
        except (ValueError, AttributeError):
            return None
    if not isinstance(text, str) or NO_SEARCH.search(text):
        return None
    match = re.fullmatch(
        r'(?:我|我们)(?:最近|这几天|刚刚|刚|现在)?(?:一直|正在|在|开始)?'
        r'(玩|看|读|追)(?:了)?(?:一款(?:叫做?|名叫)?)?(?:《([^》]{1,60})》|([^，。！？、：:；;!?《》]{2,36}?))(?:这(?:款游戏|部电影|本书))?[。！!]*',
        text.strip())
    if not match:
        return None
    title = (match[2] or match[3]).strip()
    if not match[2] and (match[1] != '玩' or re.search(r'手机|电脑|游戏机|玩具|一起|朋友|我的|自己|觉得|好玩|^游戏$', title)):
        return None
    subject = '游戏 开发商 玩法' if match[1] == '玩' else '作品 简介'
    return f'{title} {subject} 官方资料'


def _explicit(text):
    text = re.sub(r'[“「『"].*?[”」』"]', '', text)
    return bool(re.search(r'(?:帮我|给我|替我|请|麻烦).{0,12}(?:搜|查|核实)|^(?:上网|联网).{0,8}(?:搜|查|核实)|^(?:搜索|查询|核实|搜一下|查一下|查查|搜搜)|(?:search (?:for|the web)|look up|fact.check)', text, re.I))


def _context(conn):
    dialogue = getattr(conn, 'dialogue', None)
    if dialogue is None:
        return None
    with dialogue._lock:
        messages = list(dialogue.dialogue)
    users = [m for m in messages if m.role == 'user' and m.is_user_input and not m.is_temporary]
    if not users:
        return None
    current = users[-1]
    text = getattr(current, 'lookup_text', None) or current.content or ''
    if text.startswith('{'):
        try:
            wrapped = json.loads(text)
            text = wrapped.get('content', '') if isinstance(wrapped, dict) else ''
        except (ValueError, TypeError):
            pass
    fresh = 0 <= (datetime.now() - current.created_at).total_seconds() < 300
    return current.uniq_id, str(text), fresh


def mode_key(conn):
    workspace = getattr(getattr(conn, 'server', None), 'workspace_mode', None)
    state = getattr(workspace, 'state', {})
    return state.get('mode', 'standard'), state.get('revision', 0)


def searched_this_turn(conn):
    last = getattr(conn, 'web_search_last', None)
    current = _context(conn) if last else None
    return bool(current and last['turn'] == (conn.session_id, current[0], mode_key(conn)))


def _config(conn):
    result = {}
    # Read existing credentials for migration, without changing or exposing them.
    for plugin in ('get_news_from_newsnow', 'web_search'):
        for cfg in (getattr(conn, 'common_config', {}) or {}, conn.config):
            source = cfg.get('plugins', {}).get(plugin, {})
            result.update({key: source[key] for key in ('search_api_key', 'search_transport','search_timeout','search_connect_timeout') if key in source})
    return result


async def search(conn, query, *, reason=None):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        return {'status': 'failed', 'items': [], 'message': '请提供不超过500字的完整查证问题'}
    query = query.strip()
    current = _context(conn)
    session = getattr(conn, 'session_id', None)
    mode = mode_key(conn)
    turn_key = (session, current[0], mode) if current else None
    if reason == 'reply_fallback' and (not turn_key or getattr(conn, 'web_search_fallback_turn', None) != turn_key):
        return {'status': 'superseded', 'items': []}
    last = getattr(conn, 'web_search_last', None)
    if current and last and last['turn'] == turn_key:
        return copy.deepcopy(last['result'])
    from core.news.followup import detail_search_query
    news_query = detail_search_query(conn, current[1]) if current and current[2] else None
    if news_query:
        query = news_query
    fresh = current and current[2]
    if mode[0] not in LOOKUP_MODES or not fresh or NO_SEARCH.search(current[1]):
        return {'status': 'skipped', 'items': [], 'message': '本轮未联网，请依据已有资料回答，缺乏依据的细节不要猜测。'}
    explicit = _explicit(current[1])
    if not (news_query or explicit) and SMALL_TALK.fullmatch(current[1].strip()):
        return {'status': 'skipped', 'items': [], 'message': '日常寒暄直接自然回应。'}
    if SEARCH_DECLINE.fullmatch(current[1].strip()):
        return {'status': 'skipped', 'items': [], 'message': '用户已拒绝本次查询。'}
    reason = reason or ('news_detail_followup' if news_query else ('explicit_request' if explicit else 'automatic_fact_check'))
    return await _lookup(conn, query, turn_key, reason)


async def _lookup(conn, query, turn_key, reason):
    session, turn_id, mode = turn_key
    current = _context(conn)
    if not current or (conn.session_id, current[0], mode_key(conn)) != turn_key:
        return {'status': 'superseded', 'items': []}
    last = getattr(conn, 'web_search_last', None)
    if last and last['turn'] == turn_key:
        return copy.deepcopy(last['result'])
    as_of = evidence_date()
    current_fact = CURRENT_FACT_PREFIX.match(query)
    if current_fact:
        query = query[current_fact.end():].strip()
        if not query:
            return {'status': 'failed', 'items': [], 'asOf': as_of}
        if '官方' not in query:
            query = query[:500 - len(PRIMARY_SOURCE_TERMS)].rstrip() + PRIMARY_SOURCE_TERMS
    # Mark before await so repeated tool calls cannot duplicate a paid request.
    state = {'turn': turn_key, 'result': {'status': 'pending', 'items': [], 'message': '本轮查询正在进行，请勿重复请求'}}
    conn.web_search_last = state
    request_id = uuid.uuid4().hex[:12]
    try:
        logger.bind(tag=TAG).info('Web Search 已授权: request_id={}, turn_id={}, authorization={}, time_sensitive={}',
                                 request_id, turn_id, reason, bool(current_fact))
        data = await search_evidence(_config(conn), query, request_id)
        latest = _context(conn)
        if mode_key(conn) != mode or getattr(conn, 'session_id', None) != session or not latest or latest[0] != turn_id:
            result = {'status': 'superseded', 'items': [], 'message': '用户问题已切换，本次搜索结果不再使用'}
        else:
            result = {'status': data['searchStatus'], 'query': query, 'items': data['items'], 'asOf': as_of,
                      'message': data.get('warning'), 'requestId': request_id}
        state['result'] = copy.deepcopy(result)
        return result
    except Exception as exc:
        logger.bind(tag=TAG).warning('Web Search 未完成: request_id={}, type={}', request_id, type(exc).__name__)
        state['result'] = {'status': 'failed', 'items': [], 'asOf': as_of,
                           'message': '联网查询未能完成，不能据此判断有无相关资料'}
        return copy.deepcopy(state['result'])
