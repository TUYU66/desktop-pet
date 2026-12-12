import test from 'node:test';
import assert from 'node:assert/strict';
import { serviceHistory } from '../src/pages/chat/serviceReceipts.ts';

test('service confirmations attach to the saved command even when other messages intervene', () => {
  const rows = [
    { id: 1, chatType: '1', content: '切换音乐模式' },
    { id: 2, chatType: '1', content: '你好' },
    { id: 3, chatType: '4', content: '1' },
    { id: 4, chatType: '2', content: '已切换到音乐模式，让我们一起听歌吧。' },
    { id: 5, chatType: '2', content: '设备未连接，请重试。' },
  ];
  const { receipts, hidden } = serviceHistory(rows);
  assert.deepEqual([...receipts], ['1']);
  assert.deepEqual(rows.filter(row => !hidden.has(String(row.id))).map(row => row.id), [1, 2, 5]);
});

test('old hardware prompts collapse only in the corresponding command turn', () => {
  const rows = ['站起来', '好。', '站起来啦。', '继续播放音乐', '好，接着放《小雨》。', '站起来', '这次起立失败。', '今天怎么样', '好。']
    .map((content, id) => ({ id, content, chatType: [0, 3, 5, 7].includes(id) ? '1' : '2' }));
  const { receipts, hidden } = serviceHistory(rows);
  assert.deepEqual([...receipts], ['0', '3']);
  assert.deepEqual([...hidden], ['1', '2', '4']);
});

test('focus mode announces the right command receipt for new and old wording', () => {
  const rows = [
    '进入专注模式', '已切换到专注模式。准备好了就说“开始专注”。',
    '切回到专注模式', '回到专注模式了，计时还暂停着。准备好了就说“继续专注”。',
    '切到学习／工作模式', '已切换到学习工作模式，我们一起专注吧。',
  ].map((content, id) => ({ id, content, chatType: id % 2 === 0 ? '1' : '2' }));
  const { receipts, hidden } = serviceHistory(rows);
  assert.deepEqual([...receipts], ['0', '2', '4']);
  assert.deepEqual([...hidden], ['1', '3', '5']);
});

test('legacy topic selection signals stay hidden while the opening stays visible', () => {
  const rows = [
    { id: 1, chatType: '1', content: '聊天主题：旅行见闻' },
    { id: 2, chatType: '2', content: '你想起的第一个地方是哪里？' },
    { id: 3, chatType: 'user', content: '聊天主题: 阳台种花' },
    { id: 4, chatType: 'assistant', content: '那就聊阳台种花。' },
    { id: 5, chatType: '1', content: '想聊聊山上的风景' },
  ];
  const { hidden } = serviceHistory(rows);
  assert.deepEqual([...hidden], ['1', '3']);
});
