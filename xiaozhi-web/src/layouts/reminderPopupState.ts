import type { Reminder, ReminderPage } from '../api/reminder';

export function validPopupPage(value: unknown): value is ReminderPage {
  if (!value || typeof value !== 'object') return false;
  const page = value as ReminderPage;
  return Number.isFinite(page.serverNow) && Number.isInteger(page.unansweredCount) && page.unansweredCount >= 0
    && Array.isArray(page.items) && page.items.every(item => item && typeof item.id === 'string'
      && typeof item.title === 'string' && typeof item.deviceId === 'string' && Number.isFinite(item.dueAt) && item.dueAt > 0
      && Number.isInteger(item.version) && item.version >= 0
      && ['scheduled', 'dispatching', 'awaiting_confirmation', 'delivery_unknown', 'completed',
        'cancelled', 'expired', 'retry_pending', 'missed'].includes(item.status));
}

export const popupKey = (item: Reminder) => `${item.id}:${item.dueAt}`;

export const isActiveReminderRound = (item: Reminder, now: number) =>
  item.status === 'awaiting_confirmation' && item.dueAt <= now && item.deliveryCount > 0 &&
  Number.isFinite(item.ackDeadline) && item.ackDeadline > now;

export function reminderPhase(item: Reminder, now: number) {
  if (item.status === 'retry_pending') return `等待第 ${Math.min(3, item.deliveryCount + 1)} 轮提醒 · ${Math.max(0, Math.ceil((item.nextAttemptAt-now)/1000))} 秒后`;
  if (item.status === 'expired' || item.status === 'missed') return item.deliveryCount >= 3 ? '已逾期 · 三轮提醒均未回应' : '已逾期 · 请确认或重新安排';
  if (item.status === 'delivery_unknown') return `${item.lastError?.includes('未成功送达') ? '未送达' : '送达待核实'} · 请确认或重新安排`;
  if (item.status === 'awaiting_confirmation') return `第 ${Math.max(1,item.deliveryCount)} / 3 轮 · ${Math.max(0,Math.ceil((item.ackDeadline-now)/1000))} 秒内回应`;
  return `第 ${Math.min(3,item.deliveryCount+1)} / 3 轮 · 正在准备通知`;
}

export function popupReminders(items: Reminder[], onlineDeviceIds: readonly string[], now: number, dismissed: ReadonlySet<string>) {
  const connected = new Set(onlineDeviceIds);
  return items.filter(item => connected.has(item.deviceId) && isActiveReminderRound(item, now) && !dismissed.has(popupKey(item)))
    .sort((a, b) => a.dueAt - b.dueAt || a.id.localeCompare(b.id));
}
