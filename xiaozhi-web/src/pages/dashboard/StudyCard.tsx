import { useEffect, useRef, useState } from 'react';
import { Popconfirm, App, Modal, Input, InputNumber, Switch } from 'antd';
import request from '../../api/request';
import { startPolling } from '../../utils/polling';
import { BellOutlined, PauseOutlined, CaretRightOutlined, BorderOutlined } from '@ant-design/icons';
import TiltedCard from '../../components/react-bits/TiltedCard';
import CompanionCard from '../../components/motion/CompanionCard';
import './conversation-card.css';
import './study-card.css';

type Session = { id: string; deviceConnected: boolean; reminderText: string; status: 'ready' | 'running' | 'paused' | 'ended'; elapsedMs: number; award: number; breakMinutes: number; studyMinutes: number; qualifies: boolean; recentReminder: string | null; history?: { completed: string; elapsedMs: number | null }[] };

export default function StudyCard({ name, onGrowth }: {
  name: string; onGrowth: () => void;
}) {
  const { message } = App.useApp();
  const [sample, setSample] = useState<{ session: Session; received: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [offline, setOffline] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [content, setContent] = useState('');
  const [enabled, setEnabled] = useState(false);
  const [minutes, setMinutes] = useState<number | null>(25);
  const generation = useRef(0);
  const writing = useRef(false);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const polling = startPolling(async signal => {
      if (writing.current) return;
      const version = generation.current;
      try {
        const result = await request.get('/devices/study', { signal });
        if (!signal.aborted && version === generation.current && !writing.current) {
          setSample(result.data ? { session: result.data, received: Date.now() } : null);
          setOffline(false);
        }
      } catch {
        if (!signal.aborted && version === generation.current) setOffline(true);
        return false;
      }
    }, { interval: 2000, maxInterval: 8000 });
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => { polling.stop(); window.clearInterval(timer); };
  }, []);
  const session = sample?.session;
  const ended = session?.status === 'ended';
  const running = session?.status === 'running';
  const canControlTimer = session?.deviceConnected === true && !offline;
  const control = async (action: 'start' | 'pause' | 'resume' | 'finish' | 'restart' | 'break_interval', breakMinutes?: number) => {
    if (!session || writing.current || offline || (action !== 'break_interval' && !canControlTimer)) return;
    generation.current++;
    writing.current = true;
    setBusy(true);
    try {
      const result = await request.post('/devices/study', { sessionId: session.id, action, breakMinutes, reminderText: action === 'break_interval' ? content.trim() : undefined });
      setSample({ session: result.data, received: Date.now() });
      setOffline(false);
      if (action === 'break_interval') setSettingsOpen(false);
      if (action === 'start') message.success('开始计时了');
      if (action === 'finish') message.success(result.data.award ? `这次专注结束了，亲密度 +${result.data.award}` : '这次专注结束了');
    } catch (error) {
      message.error(error instanceof Error ? error.message : '专注操作失败');
    } finally {
      writing.current = false;
      setBusy(false);
    }
  };
  const seconds = sample ? Math.floor((sample.session.elapsedMs + (running && canControlTimer ? Math.max(0, now - sample.received) : 0)) / 1000) : 0;
  const clock = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(part => String(part).padStart(2, '0')).join(':');
  return <><div className="conversation-hero overview-focus"><CompanionCard label="专注模式" decorativeMotion={false}>
    <div className="conversation-copy">
      <h2>和{name}一起专注</h2>
      <div className="study-time" role="timer" aria-label="本次专注时长">{session ? clock : '--:--:--'}</div>
      <div className="study-controls">
        <button className="study-primary" type="button" disabled={!canControlTimer || busy} onClick={() => control(session?.status === 'ready' ? 'start' : ended ? 'restart' : running ? 'pause' : 'resume')}>
          {running ? <PauseOutlined /> : <CaretRightOutlined />}{session?.status === 'ready' ? '开始专注' : ended ? '重新开始' : running ? '暂停' : '继续'}
        </button>
        <Popconfirm key={session?.id} title="结束本次专注？" description={!session?.qualifies ? `未满 ${session?.studyMinutes ?? '…'} 分钟，结束后不会记录这段专注。` : '确认后会记录这段专注，亲密度按今日任务次数和剩余积分结算。'}
          okText="确认完成" cancelText="返回" onConfirm={() => control('finish')} okButtonProps={{ disabled: !canControlTimer }}>
          <button type="button" disabled={!canControlTimer || session?.status === 'ready' || ended || busy}><BorderOutlined />{ended ? '已结束' : '结束'}</button>
        </Popconfirm>
      </div>
    </div>
    <button className="conversation-pet study-pet" type="button" onClick={onGrowth} aria-haspopup="dialog">
      <TiltedCard>
        <img src={import.meta.env.BASE_URL + 'study-companion.webp'} width="768" height="512" alt="" />
      </TiltedCard>
      <span>查看成长 ›</span>
    </button>
    <div className="conversation-status" role="status">{offline ? '计时同步中' : canControlTimer ? '设备已连接' : '等待设备连接'}</div>
    </CompanionCard></div><div className="study-tools"><section className="surface"><h3><BellOutlined /> 循环提醒设置</h3><p>{session?.breakMinutes ? `每专注 ${session?.breakMinutes} 分钟提醒一次` : '已关闭'}</p>
    <button type="button" className="study-config-button" disabled={!session || busy || offline} onClick={() => {
      setContent(session?.reminderText || '起来休息一下吧。'); setEnabled(!!session?.breakMinutes); setMinutes(session?.breakMinutes || 25); setSettingsOpen(true);
    }}>设置提醒</button>
    {session?.recentReminder && <p role="status">{session.recentReminder}</p>}
    <Modal title="循环提醒设置" open={settingsOpen} onCancel={() => setSettingsOpen(false)}
      okText="保存" cancelText="取消" confirmLoading={busy}
      okButtonProps={{ disabled: !session || offline || !content.trim() || (enabled && (!minutes || !Number.isInteger(minutes) || minutes < 1 || minutes > 1440)) }}
      onOk={() => control('break_interval', enabled ? minutes! : 0)}>
      <p><Switch aria-label="开启循环提醒" checked={enabled} onChange={setEnabled} /> 开启循环提醒</p>
      {enabled && <label>每专注 <InputNumber aria-label="提醒间隔（分钟）" min={1} max={1440} value={minutes} onChange={setMinutes} /> 分钟提醒一次</label>}
      <label>提醒内容<Input maxLength={120} value={content} onChange={e => setContent(e.target.value)} /></label>
    </Modal>
  </section><section className="surface"><h3>近 7 天专注记录</h3>
    {session?.history?.length ? <ul className="study-log">{session.history.map((item, i) =>
      <li key={item.completed + i}><time>{new Date(item.completed).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</time>
        <strong>{item.elapsedMs ? `${Math.floor(item.elapsedMs / 60000)} 分钟` : `满 ${session.studyMinutes} 分钟`}</strong></li>)}</ul> :
      <p>{session ? `完成一段满 ${session.studyMinutes} 分钟的专注后，记录会显示在这里。` : '正在读取专注记录…'}</p>}
  </section></div></>;
}
