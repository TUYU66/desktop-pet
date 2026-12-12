import assert from 'node:assert/strict';
import test from 'node:test';
import { chatTime, isInChatSession } from '../src/pages/chat/chatTime.ts';

test('a resumed chat retains messages before and after mode changes but excludes other modes', () => {
  const at = (second: number) => `2026-12-11T15:24:${String(second).padStart(2, '0')}.123`;
  const since = chatTime(at(5));
  const gaps = [[chatTime(at(10)), chatTime(at(25))], [chatTime(at(35)), chatTime(at(50))]] as const;
  const seconds = [4, 5, 9, 10, 20, 24, 25, 30, 35, 49, 50, 55];

  assert.deepEqual(seconds.filter(second => isInChatSession(at(second), since, gaps)), [5, 9, 25, 30, 50, 55]);
  assert.equal(isInChatSession(at(55), null, gaps), false);
  assert.equal(isInChatSession(at(9), chatTime(at(50)), []), false);
});
