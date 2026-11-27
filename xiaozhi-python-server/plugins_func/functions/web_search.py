"""Public Web Search, including authorized Douyin bulletin detail follow-ups."""
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from core.web_search.chat import reply_context
from core.web_search.service import search

DESCRIPTION = {'type': 'function', 'function': {
    'name': 'web_search',
    'description': '查询公开网页。遇到不熟悉的具体作品、人物、概念或时效性信息，需要事实依据时主动调用，无需用户先说帮我查。追问榜单条目时用真实标题。依据可靠资料自然回复；纯感受、寒暄、设备操作无需搜索，用户要求离线时不查。',
    'parameters': {'type': 'object', 'additionalProperties': False, 'required': ['query'],
                   'properties': {'query': {'type': 'string', 'maxLength': 500,
                                            'description': '只填写公开对象及待核实事实。查询最新进展、当前状态、价格或版本等时用「时效：」作前缀，搜索对应的一手来源。不提交个人经历或身份。'}}},
}}


@register_function('web_search', DESCRIPTION, ToolType.SYSTEM_CTL)
async def web_search(conn, query):
    data = await search(conn, query, reason='reply_fallback')
    if data['status'] in ('pending', 'superseded'):
        message = data.get('message') or '本次联网查询未能完成。'
        return ActionResponse(Action.RESPONSE, result=message, response=message)
    return ActionResponse(Action.REQLLM, reply_context(data), None)
