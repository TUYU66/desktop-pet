import { startPolling } from '../../utils/polling';
import useServerClock from '../../hooks/useServerClock';
import { reminderPhase } from '../../layouts/reminderPopupState';
import PageDoodle from '../../components/PageDoodle';
import CountUp from '../../components/react-bits/CountUp';
import { useCallback, useEffect, useRef, useState } from 'react';
import { App, Alert, Button, Dropdown, Form, Input, Modal, Popconfirm, Select, Slider, Space, Spin, Tabs, Tag } from 'antd';
import { BellOutlined, ClockCircleOutlined, DownOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { createReminder, getReminders, getReminderDevices, reminderAction, changeReminder, planAction as legacyPlanAction, deleteReminderHistory, getReminderSettings, saveReminderMusicSettings } from '../../api/reminder';
import type { Reminder, ReminderPlan, ReminderPage } from '../../api/reminder';
import request, { ApiError } from '../../api/request';
import FutureDateInput from './FutureDateInput';
import ScheduleFields from './ScheduleFields';
import { recurrenceCode, recurrenceLabel, nextTrigger, type ScheduleTime } from './scheduleTime';
import { useUserStore } from '../../store/userStore';
import './reminders.css';

const reminderStates: Record<string, [string, string]> = {
  scheduled: ['等待发送', 'blue'], dispatching: ['正在发送', 'processing'],
  awaiting_confirmation: ['等待回应', 'gold'], delivery_unknown: ['发送待核实', 'orange'],
  completed: ['已完成', 'green'], cancelled: ['已取消', 'default'], expired: ['已逾期', 'orange'],
  retry_pending: ['等待下次提醒', 'gold'], missed: ['已逾期', 'orange'],
};
const unanswered = new Set(['scheduled', 'dispatching', 'awaiting_confirmation', 'retry_pending', 'delivery_unknown', 'missed', 'expired']);
const legacyTerminal = new Set(['completed', 'cancelled', 'expired', 'missed']);
const historyCategories = {
  expired: { label: '已逾期', color: 'orange' },
  cancelled: { label: '已取消', color: 'default' },
  completed: { label: '已完成', color: 'green' },
};
type HistoryCategory = keyof typeof historyCategories;
type HistoryFilter = 'all' | HistoryCategory;
const historyCategory = (item: Reminder): HistoryCategory => item.status === 'missed' ? 'expired' : item.status as HistoryCategory;
const dateLabel = (value: number) => Number.isFinite(value) ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) : '时间待核实';
const inputDate = (value: number | null) => value === null || !Number.isFinite(value) ? undefined : new Date(value + 8 * 3600000).toISOString().slice(0, 16);
const timestamp = (value?: string) => value ? new Date(value + '+08:00').getTime() : null;
const validTime = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
function queueTime(value: number) {
  const date = new Date(value);
  return {
    date: date.toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }),
    clock: date.toLocaleTimeString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false, hour: '2-digit', minute: '2-digit', ...(date.getUTCSeconds() ? { second: '2-digit' as const } : {}) }),
  };
}
type Device = { deviceId: string; name?: string };
type LegacyValues = { title: string; date: string };
type LegacyPlanValues = ScheduleTime & { title: string };
function createRequestId() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

function ScheduleCreate({ devices, deviceError, now, onSaved }: { devices: Device[]; deviceError: string; now: number; onSaved: () => void }) {
  const [form] = Form.useForm<ScheduleTime & { title: string; deviceId: string }>();
  const recurrence = Form.useWatch('recurrence', form);
  const [busy, setBusy] = useState(false);
  const owner = useUserStore(state => state.user?.id);
  const storageKey = 'schedule-create:' + String(owner);
  type Draft = Parameters<typeof createReminder>[0];
  const [pending, setPending] = useState<Draft | null>(() => {
    try {
      const value = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
      return value && typeof value.requestId === 'string' && typeof value.title === 'string' && typeof value.deviceId === 'string' && validTime(value.triggerAt) ? value : null;
    } catch { return null; }
  });
  const lock = useRef(false);
  const { message } = App.useApp();
  const submit = async () => {
    if (lock.current) return;
    lock.current = true; setBusy(true);
    const verifying = pending !== null;
    let body = pending;
    try {
      if (!body) {
        const values = await form.validateFields();
        const triggerAt = nextTrigger(values, now);
        const title = values.title?.trim();
        if (!title || title.length > 120 || !Number.isFinite(triggerAt) || triggerAt <= now) throw new Error('请填写提醒内容并选择未来时间。');
        const deviceId = devices.length === 1 ? devices[0].deviceId : values.deviceId;
        if (deviceError || !devices.some(device => device.deviceId === deviceId)) throw new Error(deviceError || '请确认提醒设备后再保存。');
        body = { requestId: createRequestId(), title, deviceId, triggerAt, recurrence: recurrenceCode(values) };
        sessionStorage.setItem(storageKey, JSON.stringify(body));
        setPending(body);
      }
      const result = await createReminder(body);
      const saved = result.data;
      const original = saved?.creation;
      if (saved?.id !== body.requestId || original?.requestId !== body.requestId || original.deviceId !== body.deviceId || original.title !== body.title || original.triggerAt !== body.triggerAt || original.recurrence !== (body.recurrence ?? 'once') || original.seconds !== (body.seconds ?? null) || !saved.current || ![...Object.keys(reminderStates), 'active', 'paused', 'history_removed'].includes(saved.current.status)) throw new Error('创建回执未确认，请核实原请求。');
      sessionStorage.removeItem(storageKey); setPending(null); form.resetFields();
      const state = reminderStates[saved.current.status]?.[0] || ({ active: '进行中', paused: '已暂停', history_removed: '历史已清理' } as Record<string,string>)[saved.current.status];
      message.success(`已核实原创建：${body.title}，原安排 ${dateLabel(body.triggerAt!)}；核实时状态：${state}。`); onSaved();
    } catch (error) {
      const code = errorCode(error);
      // Only a first definitive refusal permits a new creation ID. A conflict
      // or a refusal during verification cannot resolve an earlier unknown result.
      if (!verifying && [400, 401, 403, 404].includes(code || 0)) { sessionStorage.removeItem(storageKey); setPending(null); }
      if (error instanceof Error) message.error(body && (verifying || code === 409)
        ? errorText(error) + ' 原请求仍待核实，请检查日程记录或继续核实原请求。'
        : errorText(error));
    } finally { lock.current = false; setBusy(false); }
  };
  return <div className="task-editor">
    {pending && <Alert type="warning" showIcon title="原请求尚待核实" description={<Space wrap><span>{pending.title} · {dateLabel(pending.triggerAt!)}</span><Button loading={busy} onClick={() => void submit()}>核实原请求</Button></Space>} />}
    <Form form={form} layout="vertical" initialValues={{ recurrence: 'once' }} disabled={busy || !!pending} onFinish={() => void submit()}>
      <Form.Item name="title" label="提醒内容" rules={[{ required: true, whitespace: true }, { max: 120 }]}><Input maxLength={120} /></Form.Item>
      <ScheduleFields recurrence={recurrence} now={now} />
      {devices.length > 1 && <Form.Item name="deviceId" label="提醒设备" rules={[{ required: true, message: '请选择提醒设备' }]}><Select options={devices.map(device => ({ value: device.deviceId, label: device.name || device.deviceId }))} /></Form.Item>}
      {deviceError && <p role="alert">{deviceError}</p>}
      <div className="schedule-create-actions">
        <Button type="primary" htmlType="submit" loading={busy} disabled={!!pending || !devices.length || !!deviceError}>保存提醒</Button>
      </div>
    </Form>
  </div>;
}

function errorCode(error: unknown) { return error instanceof ApiError ? Number(error.code || error.status) : undefined; }
function errorText(error: unknown) { return error instanceof Error ? error.message : '操作未完成，请刷新核实。'; }
function reminderValid(item: Reminder): boolean {
  return !!item && typeof item.id === 'string' && typeof item.title === 'string' && typeof item.deviceId === 'string' && item.status in reminderStates && Number.isInteger(item.version) && validTime(item.dueAt) && validTime(item.scheduledAt);
}
function planValid(item: ReminderPlan): boolean {
  return !!item && typeof item.id === 'string' && typeof item.title === 'string' && typeof item.recurrence === 'string' && Number.isInteger(item.version) && ['active', 'paused', 'cancelled'].includes(item.status) && validTime(item.initialAt) && validTime(item.nextAt);
}
function pageValid(page: ReminderPage): boolean {
  return !!page && Array.isArray(page.items) && page.items.every(reminderValid) && Array.isArray(page.plans) && page.plans.every(planValid) && validTime(page.serverNow) && Number.isInteger(page.itemTotal) && page.itemTotal >= page.items.length && Number.isInteger(page.unansweredCount) && page.unansweredCount >= 0;
}
function ReminderDetails({ reminder, remindAt }: { reminder: Reminder; remindAt: number }) {
  const arranged = reminder.scheduledAt || remindAt;
  return <div className="reminder-meta"><p>安排时间：{dateLabel(arranged)}</p>
    {arranged !== remindAt && <p>原定时间：{dateLabel(remindAt)}</p>}
    {reminder.dueAt !== arranged && <p>当前发送时间：{dateLabel(reminder.dueAt)}</p>}
    {reminder.status === 'retry_pending' && reminder.nextAttemptAt > 0 && <p>下次尝试：{dateLabel(reminder.nextAttemptAt)}</p>}
    {reminder.status === 'awaiting_confirmation' && <p>回复“收到”或“知道了”完成本次提醒。</p>}
    {(reminder.status === 'missed' || (reminder.status === 'expired' && reminder.deliveryCount >= 3)) && <p>多次提醒后仍未回应，本轮提醒已结束。</p>}
    {reminder.lastError && <p role="alert">{reminder.lastError}</p>}
  </div>;
}

function ReminderMusicSettings({ refreshKey }: { refreshKey: number }) {
  const { message } = App.useApp();
  const [musicVolume, setMusicVolume] = useState(30);
  const [musicTrackId, setMusicTrackId] = useState<string | null>(null);
  const [tracks, setTracks] = useState<{ id: string; name: string }[]>([]);
  const [tracksReady, setTracksReady] = useState(false);
  const [musicReady, setMusicReady] = useState(false);
  const [saving, setSaving] = useState<'track' | 'volume' | null>(null);
  const [musicError, setMusicError] = useState('');
  const [trackError, setTrackError] = useState('');
  const [playbackWarning, setPlaybackWarning] = useState('');
  const alive = useRef(false);
  const readLife = useRef(0);
  const loadMusic = useCallback(async (signal?: AbortSignal) => {
    const generation = readLife.current;
    const current = () => alive.current && generation === readLife.current && !signal?.aborted;
    try {
      const result = await getReminderSettings(signal);
      if (!current()) return;
      if (!Number.isInteger(result.data?.musicVolume) || result.data.musicVolume < 0 || result.data.musicVolume > 100) throw new Error('提醒音乐设置返回不完整');
      setMusicVolume(result.data.musicVolume); setMusicTrackId(result.data.musicTrackId || null); setMusicReady(true); setMusicError('');
    } catch { if (current()) { setMusicReady(false); setMusicError('音乐设置读取失败，请刷新重试。'); } return false; }
  }, []);
  const loadTracks = useCallback(async (signal: AbortSignal) => {
    const generation = readLife.current;
    const current = () => alive.current && generation === readLife.current && !signal.aborted;
    try {
      const result = await request.get('/music', { signal });
      if (!current()) return;
      if (!Array.isArray(result.data?.tracks) || !result.data.tracks.every((track: { id: string; name: string }) => typeof track.id === 'string' && typeof track.name === 'string')) throw new Error('音乐库返回不完整');
      setTracks(result.data.tracks); setTracksReady(true); setTrackError('');
      setPlaybackWarning((result.data.devices || []).map((device: { reminderMusicWarning?: string }) => device.reminderMusicWarning).filter(Boolean).join('；'));
    } catch { if (current()) { setTracksReady(false); setTrackError('音乐库暂时无法读取，仍可选择默认提醒音乐。'); } return false; }
  }, []);
  useEffect(() => {
    alive.current = true; ++readLife.current;
    const controller = new AbortController();
    void loadMusic(controller.signal);
    const polling = startPolling(loadTracks, { interval: 30000, maxInterval: 120000 });
    return () => { alive.current = false; controller.abort(); polling.stop(); };
  }, [loadMusic, loadTracks, refreshKey]);
  const save = async (field: 'track' | 'volume') => {
    if (saving || !musicReady) return;
    setSaving(field);
    try {
      const result = await saveReminderMusicSettings(field === 'volume' ? { musicVolume } : { musicTrackId });
      if (field === 'volume' ? result.data?.musicVolume !== musicVolume : (result.data?.musicTrackId || null) !== musicTrackId) throw new Error('音乐设置回执未确认，请刷新核实。');
      if (alive.current) message.success(field === 'volume' ? '提醒音量已保存。' : '提醒歌曲已保存。');
    } catch (error) { if (alive.current) { message.error(errorText(error)); await loadMusic(); } }
    finally { if (alive.current) setSaving(null); }
  };
  const missing = !!musicTrackId && !tracks.some(track => track.id === musicTrackId);
  return <div className="reminder-music-settings">
    {musicError && <Alert type="warning" title={musicError} action={<Button onClick={() => void loadMusic()}>重试</Button>} />}
    <div className="reminder-music-groups"><div className="reminder-music-group"><h3><label htmlFor="reminder-track">提醒歌曲</label></h3><div className="reminder-music-track-row"><Select id="reminder-track" value={musicTrackId || 'default'} onChange={value => setMusicTrackId(value === 'default' ? null : value)} disabled={!musicReady || !!saving}
      options={[{ value: 'default', label: '默认提醒音乐' }, ...tracks.map(track => ({ value: track.id, label: track.name })), ...(missing ? [{ value: musicTrackId!, label: tracksReady ? '已保存的歌曲已失效' : '已保存的歌曲待核实' }] : [])]} />
      <Button loading={saving === 'track'} disabled={!musicReady || !!saving} onClick={() => void save('track')}>保存选曲</Button></div>
    {missing && tracksReady && <Alert type="warning" title="已保存的歌曲已失效，请重新选曲。" />}
    {trackError && <p role="alert">{trackError}</p>}{playbackWarning && <Alert type="warning" title={playbackWarning} />}
    <p className="reminder-meta">回应“收到”后停止本次提醒音乐。</p></div>
    <div className="reminder-music-group"><h3><label htmlFor="reminder-volume">提醒音量</label></h3><div className="reminder-music-volume-row"><div className="reminder-music-slider"><Slider id="reminder-volume" min={0} max={100} step={5} value={musicVolume} onChange={setMusicVolume} disabled={!musicReady || !!saving} marks={{ 0: '静音', 100: '100%' }} /><output>{musicVolume}%</output></div>
      <Button loading={saving === 'volume'} disabled={!musicReady || !!saving} onClick={() => void save('volume')}>保存音量</Button></div>
    <p className="reminder-meta">0 为提醒音乐静音，不影响语音音量。</p></div></div>
  </div>;
}

export default function Reminders() {
  const { message } = App.useApp();
  const [legacyForm] = Form.useForm<LegacyValues>();
  const [legacyPlanForm] = Form.useForm<LegacyPlanValues>();
  const legacyPlanRecurrence = Form.useWatch('recurrence', legacyPlanForm);
  const [snapshot, setSnapshot] = useState<{ data: ReminderPage } | null>(null);
  const [loading, setLoading] = useState(false);
  const [readError, setReadError] = useState('');
  const [devices, setDevices] = useState<Device[]>([]);
  const [deviceError, setDeviceError] = useState('');
  const [now, setNow] = useState(Date.now());
  const [working, setWorking] = useState('');
  const [editConflict, setEditConflict] = useState(false);
  const [legacyEditing, setLegacyEditing] = useState<Reminder | null>(null);
  const [legacyPlanEditing, setLegacyPlanEditing] = useState<ReminderPlan | null>(null);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyFilter, setHistoryFilter] = useState<HistoryFilter>('all');
  const [configDialog, setConfigDialog] = useState<'create' | 'music' | null>(null);
  const [musicRefreshKey, setMusicRefreshKey] = useState(0);
  const alive = useRef(false);
  const life = useRef(0);
  const readEpoch = useRef(0);
  const readController = useRef<AbortController | null>(null);
  const readPending = useRef<Promise<boolean | void> | null>(null);
  const writeLock = useRef(false);
  const refreshBadge = () => window.dispatchEvent(new Event('xiaozhi:reminders-state'));
  const stopRead = useCallback(() => { readEpoch.current += 1; readController.current?.abort(); }, []);

  const load = useCallback(async (signal?: AbortSignal) => {
    const epoch = readEpoch.current;
    if (!alive.current || document.hidden || writeLock.current || signal?.aborted) return;
    if (readPending.current && !readController.current?.signal.aborted) return readPending.current;
    if (readPending.current) await readPending.current;
    if (!alive.current || document.hidden || writeLock.current || epoch !== readEpoch.current || signal?.aborted) return;
    if (readPending.current) return readPending.current;
    const controller = new AbortController();
    readController.current = controller;
    const abort = () => controller.abort();
    signal?.addEventListener('abort', abort, { once: true });
    setLoading(true);
    const current = () => alive.current && !document.hidden && epoch === readEpoch.current && !controller.signal.aborted;
    const run = (async () => {
      try {
        const result = await getReminders(controller.signal);
        if (!current()) return;
        if (!pageValid(result.data)) throw new Error('日程列表返回不完整，请刷新核实。');
        setSnapshot({ data: result.data });
        setNow(result.data.serverNow);
        setReadError('');
      } catch (error) {
        if (current()) setReadError(errorText(error));
        return false;
      } finally { signal?.removeEventListener('abort', abort); if (current()) setLoading(false); }
    })();
    readPending.current = run;
    const result = await run;
    if (readPending.current === run) readPending.current = null;
    return result;
  }, []);

  const loadDevices = useCallback(async () => {
    const currentLife = life.current;
    try {
      const result = await getReminderDevices();
      if (!alive.current || currentLife !== life.current) return;
      if (!Array.isArray(result.data) || !result.data.every((device: Device) => typeof device.deviceId === 'string'))
        throw new Error('设备列表返回不完整');
      setDevices(result.data);
      setDeviceError('');

    } catch (error) {
      if (alive.current && currentLife === life.current) setDeviceError('提醒设备读取失败：' + errorText(error));
    }
  }, []);

  useEffect(() => {
    alive.current = true; life.current += 1;
    void loadDevices();
    return () => { alive.current = false; life.current += 1; stopRead(); };
  }, [loadDevices, stopRead]);
  useEffect(() => {
    stopRead();
    const polling = startPolling(signal => load(signal), { interval: 4000, maxInterval: 30000 });
    const visibility = () => { if (document.hidden) stopRead(); };
    document.addEventListener('visibilitychange', visibility);
    return () => { stopRead(); polling.stop(); document.removeEventListener('visibilitychange', visibility); };
  }, [load, stopRead]);

  const fresh = !!snapshot && !readError;
  const disabled = !fresh || !!working;
  const manualRefresh = () => { stopRead(); void load(); void loadDevices(); setMusicRefreshKey(value => value + 1); refreshBadge(); };
  const runLegacyPlanAction = async (item: ReminderPlan, action: 'pause' | 'resume' | 'cancel' | 'edit', values?: { title: string; triggerAt: number; recurrence: string }) => {
    if (disabled || writeLock.current) return;
    writeLock.current = true; setWorking('legacy-plan:' + item.id); stopRead();
    const currentLife = life.current;
    try {
      const result = await legacyPlanAction(item, action, values);
      if (typeof result.data !== 'string' || !result.data) throw new Error('周期操作回执未确认，请刷新核实。');
      if (alive.current && currentLife === life.current) {
        message.success('独立提醒周期已更新，已生成的提醒保留。');
        if (action === 'edit') { setLegacyPlanEditing(null); setEditConflict(false); }
      }
    } catch (error) {
      if (alive.current && currentLife === life.current) {
        if (errorCode(error) === 409) setEditConflict(true);
        message.error(errorText(error) + ' 请刷新核实，不会自动重试。');
      }
    } finally {
      writeLock.current = false;
      if (alive.current && currentLife === life.current) { setWorking(''); refreshBadge(); void load(); }
    }
  };
  const openLegacyPlanEdit = (item: ReminderPlan) => {
    const anchor = item.initialAt;
    setLegacyPlanEditing(item); setEditConflict(false);
    legacyPlanForm.setFieldsValue({ title: item.title, recurrence: item.recurrence.startsWith('weekly:') ? 'selected' : item.recurrence, selectedDays: item.recurrence.startsWith('weekly:') ? item.recurrence.slice(7).split(',').map(d => Number(d) % 7) : [],
      time: inputDate(anchor)?.slice(11, 16), weekday: new Date(anchor + 8 * 3600000).getUTCDay() });
  };
  const saveLegacyPlanEdit = async () => {
    if (!legacyPlanEditing || disabled || editConflict) return;
    try {
      const values = await legacyPlanForm.validateFields();
      const title = values.title?.trim();
      const triggerAt = nextTrigger(values, now);
      if (!title || title.length > 120 || !Number.isFinite(triggerAt) || triggerAt <= now || !['daily', 'weekly', 'weekdays', 'selected'].includes(values.recurrence || ''))
        throw new Error('请填写提醒内容并选择有效的周期时间。');
      await runLegacyPlanAction(legacyPlanEditing, 'edit', { title, triggerAt, recurrence: recurrenceCode(values) });
    } catch (error) { if (error instanceof Error) message.error(error.message); }
  };
  const legacyAction = async (selected: Reminder | Reminder[], action: 'confirm' | 'snooze' | 'cancel' | 'delete' | 'edit', values?: LegacyValues) => {
    if (disabled || writeLock.current) return;
    const items = Array.isArray(selected) ? selected : [selected];
    const batch = items.length > 1;
    writeLock.current = true; setWorking('reminder'); stopRead();
    const currentLife = life.current;
    const current = () => alive.current && currentLife === life.current;
    const failures: string[] = [];
    let succeeded = 0;
    try {
      for (const item of items) {
        if (!current()) return;
        try {
          if (action === 'delete') {
            const result = await deleteReminderHistory(item);
            if (result.data !== '记录已删除') throw new Error('删除结果尚未确认。');
          } else {
            const at = values ? timestamp(values.date) : null;
            if (action === 'edit' && (!values?.title?.trim() || !validTime(at) || at <= now)) throw new Error('请填写提醒内容并选择未来时间。');
            const result = action === 'edit' ? await changeReminder(item, values!.title.trim(), at!) : await reminderAction(item, action);
            if (!reminderValid(result.data) || result.data.id !== item.id) throw new Error('提醒操作回执未确认。');
          }
          succeeded += 1;
        } catch (error) {
          failures.push(batch ? `“${item.title}”${errorText(error)}` : errorText(error));
        }
      }
      if (!current()) return;
      if (succeeded) {
        const feedback = {
          confirm: batch ? `已确认 ${succeeded} 条提醒。` : '本次提醒已完成。',
          snooze: batch ? `已延后 ${succeeded} 条提醒。` : '提醒已延后5分钟。',
          cancel: '后续提醒已取消。', delete: '提醒历史已删除。', edit: '提醒已保存。',
        };
        message.success(feedback[action]);
        if (action === 'edit') setLegacyEditing(null);
      }
      if (failures.length) message.error(failures.join('；') + ' 请刷新核实。');
    } finally {
      writeLock.current = false;
      if (current()) { setWorking(''); refreshBadge(); void load(); }
    }
  };
  const data = snapshot?.data;
  const displayNow = useServerClock(data?.serverNow);
  const openItems = data?.items.filter(item => unanswered.has(item.status)).sort((a, b) => a.dueAt - b.dueAt) ?? [];
  const pendingItems = openItems.filter(item => item.dueAt <= displayNow);
  const upcomingItems = openItems.filter(item => item.dueAt > displayNow);
  const visiblePlans = data?.plans.filter(plan => plan.status === 'active' || plan.status === 'paused') || [];
  const history = (data?.items.filter(item => legacyTerminal.has(item.status)) || []).sort((a, b) => b.scheduledAt - a.scheduledAt);
  const filteredHistory = historyFilter === 'all' ? history : history.filter(item => historyCategory(item) === historyFilter);
  const historyCounts = {
    all: history.length,
    expired: history.filter(item => historyCategory(item) === 'expired').length,
    cancelled: history.filter(item => historyCategory(item) === 'cancelled').length,
    completed: history.filter(item => historyCategory(item) === 'completed').length,
  };
  const historyPages = Math.max(1, Math.ceil(filteredHistory.length / 6));
  const visibleHistoryPage = Math.min(historyPage, historyPages);
  const historyItems = filteredHistory.slice((visibleHistoryPage - 1) * 6, visibleHistoryPage * 6);
  const legacyButtons = (item: Reminder, highlight = false) => <Space size={highlight ? 8 : 4} wrap>
    {unanswered.has(item.status) && item.dueAt <= displayNow && <><Button size="small" type={highlight ? 'primary' : 'default'} disabled={disabled} onClick={() => void legacyAction(item, 'confirm')}>知道了</Button>
      <Button size="small" disabled={disabled} onClick={() => void legacyAction(item, 'snooze')}>5分钟后提醒</Button></>}
    {!legacyTerminal.has(item.status) && <><Button size="small" disabled={disabled} onClick={() => { setLegacyEditing(item); legacyForm.setFieldsValue({ title: item.title, date: inputDate(item.scheduledAt || item.dueAt) }); }}>修改提醒</Button>
      <Popconfirm title="取消后续提醒？" onConfirm={() => void legacyAction(item, 'cancel')}><Button size="small" disabled={disabled}>取消提醒</Button></Popconfirm></>}
    {legacyTerminal.has(item.status) && <Popconfirm title="删除这条日程提醒历史？" description="删除后不再显示，周期模板不受影响。" onConfirm={() => void legacyAction(item, 'delete')}>
      <Button size="small" danger disabled={disabled}>删除历史</Button></Popconfirm>}
  </Space>;
  const reminderRows = (items: Reminder[], pending: boolean) => items.map(item => {
    const time = queueTime(item.dueAt);
    const [label, color] = reminderStates[item.status];
    const statusLabel = item.status === 'scheduled' ? (pending ? '等待设备' : '待提醒') :
      item.status === 'delivery_unknown' && item.lastError?.includes('未成功送达') ? '未送达' : label;
    return <article className="schedule-row" key={item.id}>
      <time className="schedule-row-time" dateTime={new Date(item.dueAt).toISOString()}>
        <strong>{time.clock}</strong><span>{time.date}</span>
      </time>
      <div className="schedule-row-content">
        <h3>{item.title}</h3>
        {item.planId && <span className="reminder-meta">周期提醒</span>}
        <details className="schedule-row-details"><summary>提醒详情</summary><ReminderDetails reminder={item} remindAt={item.originalDueAt || item.dueAt} /></details>
      </div>
      <div className="schedule-row-status">
        <Tag color={color}>{statusLabel}</Tag>
        {(item.status === 'awaiting_confirmation' || item.status === 'retry_pending') && <p className="reminder-phase">{reminderPhase(item, displayNow)}</p>}
      </div>
      <div className="schedule-row-actions">{legacyButtons(item, pending)}</div>
    </article>;
  });

  return <div className="reminders-page page-width">
    <header className="page-heading reminder-page-heading"><h1>日程提醒<PageDoodle kind="reminder" /></h1>
      <Space wrap className="reminder-toolbar">
        <Button icon={<ReloadOutlined />} onClick={manualRefresh} disabled={!!working} aria-label="刷新日程" title="刷新日程" />
        <Button icon={<BellOutlined />} onClick={() => setConfigDialog('music')}>铃声设置</Button>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setConfigDialog('create')}>新建提醒</Button>
      </Space>
    </header>
    {readError && <Alert type="warning" showIcon title={'日程列表读取失败：' + readError} description={snapshot ? '保留上次读取的内容，操作暂不可用。请刷新核实。' : '请刷新重试。'} />}
    {snapshot && snapshot.data.itemTotal > snapshot.data.items.length && <Alert type="info" showIcon title={`当前展示 ${snapshot.data.items.length} / ${snapshot.data.itemTotal} 条提醒；未回应总数 ${snapshot.data.unansweredCount} 按全部未删除记录统计。`} />}
    {loading && !data && <div className="task-loading" role="status"><Spin size="small" /><span>正在读取日程</span></div>}
    <Tabs className="reminder-tabs" items={[
      { key: 'schedule', label: '提醒列表', children: data && <div className="surface schedule-panel">
        {pendingItems.length > 0 && <section className="schedule-group" aria-labelledby="schedule-pending-title">
          <div className="schedule-group-heading"><h2 id="schedule-pending-title">待处理 <span className="schedule-count">
            <CountUp value={pendingItems.length} active />
            <span className="schedule-count-label">{pendingItems.length} 条</span>
          </span></h2>
            {pendingItems.length > 1 && <Dropdown menu={{ items: [
              { key: 'confirm', label: '全部确认收到', onClick: () => void legacyAction(pendingItems, 'confirm') },
              { key: 'snooze', label: '全部延后 5 分钟', onClick: () => void legacyAction(pendingItems, 'snooze') },
            ] }} trigger={['click']} disabled={disabled}><Button size="small">批量处理 <DownOutlined /></Button></Dropdown>}
          </div>
          {reminderRows(pendingItems, true)}
        </section>}
        <section className="schedule-group" aria-labelledby="schedule-upcoming-title">
          <div className="schedule-group-heading"><h2 id="schedule-upcoming-title">即将提醒</h2></div>
          {reminderRows(upcomingItems, false)}
          {!upcomingItems.length && <div className="schedule-empty"><ClockCircleOutlined aria-hidden="true" /><p>暂无即将到点的提醒</p></div>}
        </section>
      </div> },
      { key: 'plans', label: '周期安排', children: data && <section className="surface schedule-panel" aria-label="周期安排">
          <p className="task-list-note">暂停或取消只影响未来周期。本次提醒可单独完成或取消。</p>
          {visiblePlans.map(plan => <article className="schedule-plan-row" key={plan.id}>
            <div className="schedule-row-content"><h3>{plan.title}</h3><p className="reminder-meta">{recurrenceLabel(plan.recurrence, plan.initialAt)}</p>
              {plan.status === 'active' && <p className="reminder-meta">下次安排 {dateLabel(plan.nextAt)}</p>}
            </div>
            <div className="schedule-row-status"><Tag color={plan.status === 'active' ? 'green' : 'default'}>{plan.status === 'active' ? '进行中' : '已暂停'}</Tag></div>
            <div className="schedule-row-actions"><Space wrap>
              <Button size="small" disabled={disabled} onClick={() => void runLegacyPlanAction(plan, plan.status === 'active' ? 'pause' : 'resume')}>{plan.status === 'active' ? '暂停周期' : '恢复周期'}</Button>
              <Button size="small" disabled={disabled} onClick={() => openLegacyPlanEdit(plan)}>修改周期</Button>
              <Popconfirm title="取消未来周期？" description="已生成的本次提醒继续保留。" onConfirm={() => void runLegacyPlanAction(plan, 'cancel')}>
                <Button size="small" disabled={disabled}>取消周期</Button></Popconfirm>
            </Space></div>
          </article>)}
          {!visiblePlans.length && <p className="schedule-empty">暂无周期安排</p>}
        </section> },
      { key: 'history', label: '历史记录', children: data && <section className="surface schedule-panel" aria-label="历史记录">
      <p className="task-list-note">已确认和取消的提醒保留7天；逾期未回应的事项保留到你处理，周期计划不受影响。</p>
      <div className="history-filters" role="group" aria-label="日程提醒历史分类">
        {(['all', 'expired', 'cancelled', 'completed'] as const).map(category => <Button key={category}
          type={historyFilter === category ? 'primary' : 'default'} aria-pressed={historyFilter === category}
          onClick={() => { setHistoryFilter(category); setHistoryPage(1); }}>
          {category === 'all' ? '全部' : historyCategories[category].label} <span className="history-filter-count">{historyCounts[category]}</span>
        </Button>)}
      </div>
      {data.itemTotal > data.items.length && <p className="task-list-note">分类数量按当前已加载的历史记录统计。</p>}
      <div className="reminder-history-list">{historyItems.map(item => <article className="reminder-history-item" key={item.id}>
        <div className="history-item-main"><h3>{item.title}</h3><Tag color={historyCategories[historyCategory(item)].color}>{historyCategories[historyCategory(item)].label}</Tag><time dateTime={new Date(item.scheduledAt).toISOString()}>{dateLabel(item.scheduledAt)}</time></div>
        <details className="history-item-details"><summary>查看详情与操作</summary><div className="history-item-body">
          <ReminderDetails reminder={item} remindAt={item.originalDueAt ?? item.dueAt} /><div className="reminder-actions">{legacyButtons(item)}</div>
        </div></details></article>)}</div>
      {!filteredHistory.length && <p className="history-empty" role="status">{historyFilter === 'all' ? '暂无日程提醒历史。' : `暂无${historyCategories[historyFilter].label}的提醒记录。`}</p>}
      {historyPages > 1 && <div className="history-pagination"><span>第 {visibleHistoryPage} / {historyPages} 页</span><Space>
        <Button size="small" disabled={visibleHistoryPage === 1} onClick={() => setHistoryPage(visibleHistoryPage - 1)}>上一页</Button>
        <Button size="small" disabled={visibleHistoryPage === historyPages} onClick={() => setHistoryPage(visibleHistoryPage + 1)}>下一页</Button></Space></div>}
    </section> },
    ]} />
    <Modal title="新建提醒" centered width={520} footer={null} open={configDialog === 'create'} onCancel={() => setConfigDialog(null)}>
      <ScheduleCreate devices={devices} deviceError={deviceError} now={now} onSaved={() => { setConfigDialog(null); manualRefresh(); }} />
    </Modal>
    <Modal title="铃声设置" centered width={520} footer={null} open={configDialog === 'music'} onCancel={() => setConfigDialog(null)} destroyOnHidden>
      <ReminderMusicSettings refreshKey={musicRefreshKey} />
    </Modal>
    <Modal title="修改日程提醒周期" open={!!legacyPlanEditing} onCancel={() => !working && setLegacyPlanEditing(null)}
      onOk={() => void saveLegacyPlanEdit()} confirmLoading={!!working} okButtonProps={{ disabled: disabled || editConflict }} cancelButtonProps={{ disabled: !!working }} destroyOnHidden>
      <p className="task-list-note">修改仅影响未来周期，已生成的本次提醒继续保留。</p>
      {editConflict && <Alert type="warning" title="周期已变化。草稿保留，请关闭窗口，从刷新后的列表重新打开。" />}
      <Form form={legacyPlanForm} layout="vertical" disabled={!!working}>
        <Form.Item name="title" label="提醒内容" rules={[{ required: true, whitespace: true }, { max: 120 }]}><Input maxLength={120} /></Form.Item>
        <ScheduleFields recurrence={legacyPlanRecurrence} now={now} plan />
      </Form>
    </Modal>
    <Modal title="修改日程提醒" open={!!legacyEditing} onCancel={() => !working && setLegacyEditing(null)}
      onOk={async () => { if (!legacyEditing || disabled) return; try { const values = await legacyForm.validateFields(); await legacyAction(legacyEditing, 'edit', values); } catch { /* Form keeps validation errors visible. */ } }}
      confirmLoading={!!working} okButtonProps={{ disabled }} cancelButtonProps={{ disabled: !!working }} destroyOnHidden>
      <Form form={legacyForm} layout="vertical" disabled={!!working}><Form.Item name="title" label="提醒内容" rules={[{ required: true, whitespace: true }, { max: 120 }]}><Input maxLength={120} /></Form.Item>
        <Form.Item name="date" label="提醒时间（北京时间）" rules={[{ required: true }]}><FutureDateInput now={now} /></Form.Item></Form>
    </Modal>
  </div>;
}
