"""Recognize requests for a platform's current list of trending items."""
import re

from .catalog import CHANNEL_MAP, SOURCE_ALIASES


PLATFORM_NAMES = {name.casefold(): name for name in CHANNEL_MAP}
PLATFORM_NAMES.update({alias.casefold(): name for alias, name in SOURCE_ALIASES.items()})
PLATFORMS = '|'.join(map(re.escape, sorted(PLATFORM_NAMES, key=len, reverse=True)))
PLATFORM = re.compile(PLATFORMS)
SOURCE_LIST = rf'(?:{PLATFORMS})(?:(?:和|及|与|以及|、|,)(?:{PLATFORMS})){{0,3}}'
PLATFORM_REPLY = re.compile(rf'(?:就看|先看|看|就)?(?P<sources>{SOURCE_LIST})(?:吧|就行)?')

MODIFIERS = (
    r'(?:请问|请|帮我|给我|麻烦|可以|能不能|我想|想|看一看|看看|看一下|看|查一下|查查|查|查看|'
    r'搜一下|说说|讲讲|告诉我|今天|今日|现在|当前|目前|实时|最近|近期|最新|这[几两]天|'
    r'都有什么|都有哪些|有什么|有哪些|有啥|上了哪些|上了什么|都在|在|的|,)'
)
LIST_REQUEST = re.compile(
    rf'{MODIFIERS}{{0,7}}'
    rf'(?:(?P<sources>{SOURCE_LIST})(?:上面|上|里)?)?'
    rf'{MODIFIERS}{{0,7}}'
    r'(?P<kind>热点榜单|热点榜|热点|热榜|热搜榜单|热搜榜|热搜|热门榜单|热门榜|榜单)'
    r'(?:(?:的)?(?:前|头|给我|来|看)?(?P<count>[一二两三四五1-5])(?:条|个|项|名)?)?'
    r'(?:都有些什么|都有什么|都有哪些|有什么|有哪些|是哪些|有啥|什么)?(?:吗|吧|呢|一下)?',
)
COUNTS = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5}


def _sources(value):
    return list(dict.fromkeys(PLATFORM_NAMES[name] for name in PLATFORM.findall(value)))


def _compact(text):
    return re.sub(r'[\s。！？!?]', '', text).replace('，', ',').rstrip(',').casefold()


def platform_reply(text):
    match = PLATFORM_REPLY.fullmatch(_compact(text))
    return _sources(match['sources']) if match else []


def bulletin_arguments(text):
    """Return NewsNow arguments, an empty source list to ask, or None for other intents."""
    phrase = _compact(text)
    match = LIST_REQUEST.fullmatch(phrase) if len(phrase) <= 96 else None
    if not match:
        return None
    if not match['sources'] and match['kind'] == '热点':
        return None  # A general content search, with no platform or list specified.
    arguments = {'sources': _sources(match['sources'] or '')}
    count = match['count']
    if count:
        arguments['count'] = int(count) if count.isascii() else COUNTS[count]
    return arguments
