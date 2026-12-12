type HistoryRow = { id: string | number; chatType: string | null; content: string };

// Exact prompts also cover older installs that stored toolbar announcements as assistant messages.
const focusModes = '专注|学习工作|学习|工作';
const modePrompts = new Map([
  ['已切换到标准模式，有事就叫我吧', '标准'],
  ['已切换到学习工作模式，我们一起专注吧', focusModes],
  ['已切换到专注模式。准备好了就说“开始专注”', focusModes],
  ['回到专注模式了，计时还暂停着。准备好了就说“继续专注”', focusModes],
  ['已切换到音乐模式，让我们一起听歌吧', '音乐'],
  ['已切换到闲聊模式，我们聊会儿天吧', '闲聊'],
]);
const clean = (text: string) => text.trim().replace(/[。.!！]+$/, '');
const isUser = (row: HistoryRow) => row.chatType === '1' || row.chatType === 'user';
function legacyMode(row: HistoryRow) {
  return row.chatType === '2' || row.chatType === 'assistant' ? modePrompts.get(clean(row.content)) : undefined;
}
const legacyActions = [
  { command: /^(?:请|你|帮我)?(?:站起来|起立|站起身|坐下|躺下|休息|往?[左右]转|转身|转过身)(?:一下|吧|来)?$/,
    pending: /^(?:好|好，往[左右]转一下|好，转个身|好，坐下来歇会儿|好，我靠回去歇会儿)$/,
    done: /^(?:站起来啦|起立完成|休息完成|好，坐好了|好，转过来啦|好，转过来了)$/ },
  { command: /^(?:请|帮我)?(?:继续|恢复|接着|暂停|停止)(?:播放|放|听)?(?:音乐|歌曲|歌)?$|^(?:上|下)一首(?:歌)?$/,
    done: /^(?:好，先暂停音乐|好，音乐停了|好的，继续播放音乐|好，正在准备音乐|好，(?:接着放|下一首放|上一首放).+)$/ },
];

export function serviceHistory(rows: HistoryRow[]) {
  const receipts = new Set<string>();
  const hidden = new Set<string>();
  let user: HistoryRow | undefined;
  for (const row of rows) {
    const id = String(row.id);
    if (row.chatType === '4') {
      receipts.add(row.content);
      hidden.add(id);
      continue;
    }
    if (row.chatType === '3' || row.chatType === 'tool') {
      hidden.add(id);
      continue;
    }
    if (isUser(row)) {
      if (/^聊天主题[：:]\s*\S/u.test(row.content.trimStart())) {
        hidden.add(id);
        user = undefined;
      } else user = row;
      continue;
    }
    const mode = legacyMode(row);
    const command = user ? clean(user.content).replace(/[，、／/\s]/g, '') : '';
    if (mode) {
      hidden.add(id);
      if (user && new RegExp('^(?:请|帮我|请帮我)?(?:切换(?:一下)?(?:回到|[到为成回])?|切到|切回(?:到)?|进入|回到|开启|打开)(?:' + mode + ')模式(?:吧|一下)?$').test(command))
        receipts.add(String(user.id));
    } else if (user && (row.chatType === '2' || row.chatType === 'assistant')) {
      const action = legacyActions.find(a => a.command.test(command));
      const reply = clean(row.content);
      if (action?.pending?.test(reply)) {
        hidden.add(id);
        continue;
      }
      if (action?.done.test(reply)) {
        hidden.add(id);
        receipts.add(String(user.id));
      }
    }
    user = undefined;
  }
  return { receipts, hidden };
}
