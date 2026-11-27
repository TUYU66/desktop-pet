"""Compatibility entry point; all news routing lives in core.news.pipeline."""
from config.logger import setup_logging
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from core.news.protocol import TOOL_DESCRIPTION, bulletin_context
from core.news.pipeline import run

GET_NEWS_FROM_NEWSNOW_FUNCTION_DESC = TOOL_DESCRIPTION
logger = setup_logging()
TAG = __name__


def init_news_description(config):
    logger.bind(tag=TAG).info('热点插件已加载：仅NewsNow当前榜单；各平台榜单条目追问先联网查证')


def _report(payload):
    return ActionResponse(Action.REQLLM, bulletin_context(payload), None)


@register_function('get_news_from_newsnow', GET_NEWS_FROM_NEWSNOW_FUNCTION_DESC, ToolType.SYSTEM_CTL)
async def get_news_from_newsnow(conn, **intent_proposal):
    return _report(await run(conn, intent_proposal))
