import useServerClock from '../hooks/useServerClock';
import { useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Modal, Space, Tag } from 'antd';
import { ClockCircleOutlined } from '@ant-design/icons';
import { reminderAction } from '../api/reminder';
import type { Reminder, ReminderPage } from '../api/reminder';
import { reminderPhase, popupKey, popupReminders } from './reminderPopupState';

const timeLabel = (value: number) => new Date(value).toLocaleString('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
});
export default function ReminderPopup({ snapshot }: { snapshot: { page: ReminderPage; onlineDeviceIds: string[] } | null }) {
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(() => new Set());
  const page = snapshot?.page;
  const clock = useServerClock(page?.serverNow);
  const now = Math.max(clock, page?.serverNow ?? 0);
  const items = snapshot ? popupReminders(snapshot.page.items, snapshot.onlineDeviceIds, now, dismissed) : [];
  const lock = useRef(false);
  const alive = useRef(false);
  const { message } = App.useApp();
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    if (!page) return;
    const currentKeys = new Set(page.items.map(popupKey));
    setDismissed(previous => {
      const retained = new Set([...previous].filter(key => currentKeys.has(key)));
      return retained.size === previous.size ? previous : retained;
    });
  }, [page]);
  useEffect(() => { if (!items.length) setError(''); }, [items.length]);

  const dismiss = () => {
    if (lock.current) return;
    setDismissed(previous => new Set([...previous, ...items.map(popupKey)]));
  };
  const act = async (selected: Reminder[], action: 'confirm' | 'snooze') => {
    if (lock.current || !selected.length) return;
    lock.current = true; setWorking(selected.length > 1 ? 'all' : selected[0].id); setError('');
    const failures: string[] = [];
    let succeeded = 0;
    try {
      for (const item of selected) {
        if (!alive.current) break;
        try {
          const result = await reminderAction(item, action, 300);
          const saved = result.data as Reminder | undefined;
          if (!saved || saved.id !== item.id || !Number.isInteger(saved.version) || saved.version < item.version
            || saved.status !== (action === 'confirm' ? 'completed' : 'scheduled')
            || (action === 'snooze' && (!Number.isFinite(saved.dueAt) || saved.dueAt <= item.dueAt))) {
            throw new Error('操作回执未确认，请核实日程记录');
          }
          succeeded += 1;
          if (alive.current) setDismissed(previous => new Set([...previous, popupKey(item)]));
        } catch (cause) {
          failures.push(`“${item.title}”：${cause instanceof Error ? cause.message : '操作未确认，请核实日程记录'}`);
        }
      }
      if (alive.current) {
        if (failures.length) {
          const detail = failures.join('；') + '。请到日程页核实。';
          setError(detail);
          message.warning(detail);
        }
        if (succeeded) message.success(action === 'confirm'
          ? (succeeded === 1 ? '好，这条提醒记为收到了。' : `好，这${succeeded}条提醒都记为收到了。`)
          : '好，5分钟后再提醒你。');
        window.dispatchEvent(new Event('xiaozhi:reminders-state'));
      }
    } finally { lock.current = false; if (alive.current) setWorking(null); }
  };
  return <Modal open={items.length > 0} title={<Space><ClockCircleOutlined />{items.length > 1 ? '有几件事到时间了' : '提醒你一件事'}</Space>}
    onCancel={dismiss} mask={{ closable: false }} keyboard={!working} closable={!working} width={560}
    footer={<Space wrap><Button disabled={!!working} onClick={dismiss}>关闭弹窗</Button>
      {items.length > 1 && <Button disabled={!!working} onClick={() => void act(items, 'snooze')}>全部延后 5 分钟</Button>}
      {items.length > 1 && <Button type="primary" loading={working === 'all'}
        disabled={!!working} onClick={() => void act(items, 'confirm')}>都收到了</Button>}</Space>}>
    <p style={{ color: '#66758c' }}>可以在这里确认，或唤醒后说“收到”。每轮通知 45 秒，未回应后间隔 5 分钟再提醒，最多三轮。关闭弹窗不算回应。</p>
    {error && <Alert type="warning" showIcon title={error} style={{ marginBottom: 12 }} />}
    <div style={{ maxHeight: '55vh', overflowY: 'auto' }}>
      {items.map(item => <section key={popupKey(item)} style={{ padding: '16px 0', borderBottom: '1px solid #edf0f6' }}>
        <Space wrap style={{ marginBottom: 8 }}><Tag color="gold">等你回应</Tag>
          <span style={{ color: '#66758c', fontSize: 13 }}>{timeLabel(item.scheduledAt || item.originalDueAt || item.dueAt)}（北京时间）</span></Space>
        <p className="reminder-phase" role="status">{reminderPhase(item, now)}</p>
        {item.lastError && <p style={{ color: '#787671', fontSize: 12 }}>通知状态：{item.lastError}</p>}
        <p style={{ margin: '0 0 12px', fontSize: 17, overflowWrap: 'anywhere' }}>{item.title}</p>
        <Space wrap><Button type="primary" loading={working === item.id} disabled={!!working} onClick={() => void act([item], 'confirm')}>收到了</Button>
          <Button disabled={!!working} onClick={() => void act([item], 'snooze')}>5分钟后再提醒</Button></Space>
      </section>)}
    </div>
  </Modal>;
}
