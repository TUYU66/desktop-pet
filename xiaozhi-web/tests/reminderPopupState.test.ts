import test from 'node:test';
import assert from 'node:assert/strict';
import type { Reminder, ReminderPage } from '../src/api/reminder.ts';
import { reminderPhase, popupKey, popupReminders, validPopupPage } from '../src/layouts/reminderPopupState.ts';

const item = (id: string, status: Reminder['status'] = 'scheduled', dueAt = 1000): Reminder => ({
  id, status, dueAt, title: id, deviceId: 'device', version: 1,
  deliveryCount: status === 'awaiting_confirmation' ? 1 : 0,
  ackDeadline: status === 'awaiting_confirmation' ? 47000 : 0,
  nextAttemptAt: dueAt, originalDueAt: dueAt, scheduledAt: dueAt, requestedAt: dueAt,
});
const page = (...items: Reminder[]): ReminderPage => ({ items, plans: [], serverNow: 2000, unansweredCount: 0, itemTotal: items.length });

test('popups contain only active rounds for their connected target device', () => {
  const rows = [item('started', 'awaiting_confirmation'), item('due'), item('sending', 'dispatching'),
    { ...item('other', 'awaiting_confirmation'), deviceId: 'other-device' },
    item('future', 'awaiting_confirmation', 3000)];
  assert.deepEqual(popupReminders(rows, [], 2000, new Set()), []);
  assert.deepEqual(popupReminders(rows, ['device'], 2000, new Set()).map(row => row.id), ['started']);
  assert.deepEqual(popupReminders(rows, ['device', 'other-device'], 2000, new Set()).map(row => row.id), ['other', 'started']);
});

test('the shared deadline closes the popup even before the scheduler advances the status', () => {
  const started = item('one', 'awaiting_confirmation');
  assert.equal(popupReminders([started], ['device'], 46999, new Set()).length, 1);
  assert.equal(popupReminders([started], ['device'], 47000, new Set()).length, 0);
  assert.equal(popupReminders([{ ...started, deliveryCount: 0 }], ['device'], 2000, new Set()).length, 0);
  assert.match(reminderPhase(started, 2000), /45 秒/);
});

test('later reconnect does not open popups for unconfirmed or finished reminders', () => {
  const statuses = ['retry_pending', 'expired', 'missed', 'delivery_unknown', 'completed', 'cancelled'] as const;
  assert.deepEqual(popupReminders(statuses.map(status => item(status, status)), ['device'], 3000, new Set()), []);
  assert.match(reminderPhase({...item('one','retry_pending'),deliveryCount:2,nextAttemptAt:302000},2000),/第 3 轮.*300 秒/);
  assert.match(reminderPhase({...item('one','expired'),deliveryCount:3},2000),/三轮/);
});

test('dismissing one round leaves a future retry or a different reminder eligible', () => {
  const closed = item('one', 'awaiting_confirmation');
  const dismissed = new Set([popupKey(closed)]);
  const rows = [closed, item('one', 'awaiting_confirmation', 1900), item('two', 'awaiting_confirmation')];
  assert.deepEqual(popupReminders(rows, ['device'], 2000, dismissed).map(row => row.id), ['two', 'one']);
});

test('malformed read cannot be used as a popup snapshot', () => {
  assert.equal(validPopupPage(page(item('one'))), true);
  assert.equal(validPopupPage({ ...page(), items: [null] }), false);
  assert.equal(validPopupPage({ ...page(), serverNow: NaN }), false);
  assert.equal(validPopupPage(page({ ...item('one'), version: -1 })), false);
  assert.equal(validPopupPage(page({ ...item('one'), deviceId: undefined as unknown as string })), false);
});
