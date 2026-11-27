"""Keep provisional search narration out of both speech and chat history."""
import re


SEARCH_LEAD = re.compile(
    r'^(?:[嗯哦啊][，, ]*)?(?:我(?:刚刚|刚|已经)?|刚刚|刚)?'
    r'(?:查到了|搜到了|查到啦|搜到啦|查了一下|搜了一下)[，,。！!：:\s]+'
)


def search_response_stream(responses, cancelled, after_search=False):
    # A model can emit ordinary text before declaring a tool. Hold that text
    # until we know whether it is an answer or a provisional search preamble.
    buffered = []
    search_requested = False
    for response in responses:
        if cancelled():
            return
        content, calls = ((response.get('content'), response.get('tool_calls'))
                          if isinstance(response, dict) else response)
        buffered.append((content, calls))
        if calls and any(call.function.name == 'web_search' for call in calls):
            search_requested = True
    if cancelled():
        return
    if search_requested:
        yield from ((None, calls) for _, calls in buffered if calls)
    elif after_search and not any(calls for _, calls in buffered):
        text = ''.join(content for content, _ in buffered if content)
        text = SEARCH_LEAD.sub('', text.lstrip(), count=1)
        if text:
            yield text, None
    else:
        yield from buffered
