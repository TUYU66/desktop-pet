"""Shared retention policy and checks against the user's exact words."""

import re

RETENTION_BY_CATEGORY = {
    "profile": "enduring_fact",
    "relationship": "enduring_fact",
    "preference": "stable_preference",
    "habit": "recurring_habit",
    "goal": "long_term_goal",
    "event": "lasting_event",
}

RETENTION_POLICY = """
【长期保存标准，两阶段共用】
自动保存必须同时满足：本轮用户原话直接支持、信息有持续意义、未来陪伴时有实际用处。
先判断值不值得保存，再选类别。证据不足，留给当前对话使用即可。
- profile / relationship：用户明确陈述的、有持续意义的个人事实或关系。
- preference：可以用于以后互动的稳定喜恶或选择。对眼前作品、推荐、聊天内容的评价，
  想聊某个主题、期待某次发布、近期正在体验某个对象，都不等于稳定偏好。
- habit：原话表达了反复且有规律的行为。只在最近、今天、这次发生的活动不算习惯。
- goal：用户明确在推进、有持续意义的目标。随口的打算、今天或待会的安排不自动保存。
- event：用户明确经历且以后仍值得回顾的事实或里程碑。普通行程、消费和日常琐事留在聊天。
- 用户明确指示记忆时，只处理指示直接覆盖的内容。临时内容用 note 保存，不能升级成习惯或偏好。
- 「别记」只阻止写入它所指的内容；「忘掉/删除这条记忆」才是删除要求。
  用户清楚纠正或结束了已有长期事实时，维护原记录，不把一个临时变化覆盖成新的长期状态。
- 用户在提问、转述、假设、开玩笑或使用指代时，不把归属不清的内容当成用户事实。
- 凭据永远不属于长期记忆，包含密码、验证码、密钥和访问令牌。
例：「我想聊那部电影」「很期待它上映」「最近在玩这个游戏」「喜欢你刚讲的故事」都不新增。
「我平时专注都听纯音乐」「我一直很喜欢摄影」「我通过了六级」可以保存有依据的事实。
"""

_CLAUSE_BREAK = re.compile(
    r"[，,。；;！？!?\r\n]|\.(?=\s|$)|"
    r"(?=对了|换个话题|顺便说(?:一句|一下)|但(?:是|(?=别|不要|不用|这次|今天|最近))|不过)"
)
_REQUEST_BOUNDARY = r"(?:^|[，,。；;！!\r\n]|\.(?=\s))"
_REMEMBER = (
    r"(?:记住|记下(?:来)?|记一下|记着|(?:记|存|保存)到(?:我的)?长期记忆(?:里)?|"
    r"(?i:\b(?:remember|note down|write down|save to memory)\b))"
)
_REQUEST_PREFIX = (
    r"(?:小兰(?:小兰)?[，,\s]*)?(?:你?(?:能不能|能|可以|可不可以)\s*)?"
    r"(?:(?:请(?:你)?|麻烦(?:你)?|帮我|替我|给我|你要|你得)\s*)*"
    r"(?:(?i:please|can you|could you|would you)\s+)?"
)
_REMEMBER_PREFIX = re.compile(
    rf"{_REQUEST_BOUNDARY}\s*{_REQUEST_PREFIX}(?:把(?:下面)?(?:这个|这[件条]事)\s*)?{_REMEMBER}"
    r"(?:以下(?:这[件条]事)?|[一这][件条]事|这个)?[：:，,\s]*(?:(?i:that)\s+)?"
)
_REMEMBER_SUFFIX = re.compile(
    rf"[，,]\s*{_REQUEST_PREFIX}{_REMEMBER}(?:这[件条]事|这个)?\s*[。.！!]*$"
)
_REMEMBER_OBJECT = re.compile(
    rf"{_REQUEST_BOUNDARY}\s*{_REQUEST_PREFIX}把\s*(?P<object>[^，,。；;！？!?\r\n]+?)"
    rf"(?:帮我|给我)?{_REMEMBER}\s*(?=$|[，,。；;！!\r\n])"
)
_NO_SAVE = re.compile(
    r"(?:别|不要|不用|不必|无需|不准)(?:再|帮我|给我)?(?:记住|记下来?|记着|记录|记(?!得|错)|保存|存入)|"
    r"(?i:\b(?:don't|do not|never)\s+(?:remember|note down|write down|save)\b)"
)
_TURN_VETO = re.compile(
    r"(?:这次|这轮|这一轮|这句话|这段话|上面(?:这些|的话)?|前面(?:这些|的话)?|都|全部)"
    r"[^，,。；;！？!?\r\n]{0,8}(?:"
    + _NO_SAVE.pattern
    + r")|(?:"
    + _NO_SAVE.pattern
    + r")(?:这次|这轮|这句话|这段话|上面(?:这些|的话)?|前面(?:这些|的话)?|任何内容"
    r"|(?i:\s+(?:this (?:turn|message)|anything)\b))"
)
_BARE_VETO = re.compile(
    r"(?:但(?:是)?|不过)?\s*(?:请)?\s*(?:先)?\s*"
    + r"(?:"
    + _NO_SAVE.pattern
    + r")(?:来|它|了|一下|这个|这些|这件事|这条|(?i:\s+(?:this|it|that)))?"
)
_CREDENTIAL = re.compile(
    r"密码|口令|验证码|(?:私|密)钥|(?:访问|登录|认证)令牌|(?i:api[\s_-]*key|access[\s_-]*token|password)"
)
_TITLE = re.compile(r"《[^》]+》")
_TRANSIENT = re.compile(
    r"最近|近期|这(?:几|两|三)天|这阵子|这段时间|(?:今|昨|明)天|刚刚?|"
    r"眼下|暂时|临时|这次|这回|当前|待会(?:儿)?|等会(?:儿)?|一会儿|今晚|"
    r"正在(?:玩|看|听|追|聊)|想(?:聊|玩|看|听)|期待|盼着|"
    r"等(?:到|着)?[^，,。；;]{1,24}(?:上线|上映|发售|发布|开播)|"
    r"(?i:\b(?:today|tonight|currently|recently|just now|this time|looking forward to|want to talk about)\b)"
)
_UNRESOLVED_PREFERENCE = re.compile(r"(?:喜欢|偏爱|讨厌|爱看|爱听)(?:他|她|它|你)(?:的|刚|这|那)")
_RECURRING = re.compile(
    r"平(?:时|常)|通常|一般(?:都|会)|经常|常常|总是|一向|向来|一直|长[期年]|"
    r"习惯|惯例|定期|固定|每(?:天|晚|早|周|月|年|次|逢|个)|"
    r"(?:都|会)坚持|(?:已经|坚持了?)[^，,。；;]{0,12}(?:年|个月)|"
    r"只要[^，,。；;]{0,20}就|一[^，,。；;]{1,12}就|"
    r"(?:星期|周)[一二三四五六日天末]|日常|工作日|"
    r"(?i:\b(?:always|usually|often|regularly|every|daily|weekly|routinely)\b)"
)


def _clauses(message):
    start = 0
    for mark in _CLAUSE_BREAK.finditer(message):
        if message[start : mark.start()].strip():
            yield start, mark.start()
        start = mark.end()
    if message[start:].strip():
        yield start, len(message)


def _authorizations(message, clauses):
    for request in _REMEMBER_PREFIX.finditer(message):
        end = _CLAUSE_BREAK.search(message, request.end())
        yield request.end(), end.start() if end else len(message)
    for request in _REMEMBER_OBJECT.finditer(message):
        yield request.span("object")
    suffix = _REMEMBER_SUFFIX.search(message)
    if suffix:
        for start, end in reversed(clauses):
            if end <= suffix.start():
                yield start, end
                break


def retention_evidence(message, evidence, category, explicit, maintenance):
    """Accept only a real span in the relevant clause, under the applicable policy."""
    if not evidence or _TURN_VETO.search(message):
        return False
    clauses = tuple(_clauses(message))
    authorizations = tuple(_authorizations(message, clauses))
    vetoes = []
    for index, (start, end) in enumerate(clauses):
        clause = message[start:end].strip()
        if not _NO_SAVE.search(clause):
            continue
        vetoes.append((start, end))
        if _BARE_VETO.fullmatch(clause):
            if index:
                vetoes.append(clauses[index - 1])
            elif len(clauses) > 1:
                vetoes.append(clauses[index + 1])
    for match in re.finditer(re.escape(evidence), message):
        start, end = match.span()
        surrounding = "，".join(
            message[left:right] for left, right in clauses if left < end and start < right
        )
        if not surrounding or _CREDENTIAL.search(surrounding):
            continue
        if any(left < end and start < right for left, right in vetoes):
            continue
        if explicit and not any(left <= start and end <= right for left, right in authorizations):
            continue
        if not maintenance:
            language = _TITLE.sub("", surrounding)
            if category in {"preference", "habit", "goal"} and _TRANSIENT.search(language):
                continue
            if (
                category == "preference"
                and not explicit
                and _UNRESOLVED_PREFERENCE.search(language)
            ):
                continue
            if category == "habit" and not _RECURRING.search(language):
                continue
        return True
    return False
