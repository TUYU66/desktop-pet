import { useEffect, useState } from 'react';
import { DownOutlined } from '@ant-design/icons';
import { Button, Drawer, Spin, Alert } from 'antd';
import './growth.css';

import request from '../../api/request';
import BlurText from '../../components/react-bits/BlurText';
import CountUp from '../../components/react-bits/CountUp';
import { startPolling } from '../../utils/polling';

type GrowthTask = [name: string, rule: string, progress: string, quota?: { complete: boolean; detail: string | null }];
type BluetoothProgress = {
  day: string;
  completed: number;
  progress: string;
  quota: NonNullable<GrowthTask[3]>;
  waiting: boolean;
};

type Growth = {
  dailyLimit: number; maxPoints: number; stageIndex: number; stages: {name: string; start: number}[]; tasks: GrowthTask[];
  points: number;
  todayPoints: number;
  records: { id: string; time: string; reason: string; points: number }[];
};

const recordDate: Intl.DateTimeFormatOptions = {
  timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
};

export default function GrowthDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [growth, setGrowth] = useState<Growth | null>(null);
  const [bluetooth, setBluetooth] = useState<BluetoothProgress | null>(null);
  const [bluetoothUnavailable, setBluetoothUnavailable] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!open) return;
    const growthPolling = startPolling(async signal => {
      try {
        const result = await request.get<{ data: Growth }, { data: Growth }>('/devices/growth', { signal });
        if (!result.data || !Array.isArray(result.data.records) || !result.data.stages?.[result.data.stageIndex] || !Array.isArray(result.data.tasks)) throw new Error();
        if (!signal.aborted) { setGrowth(result.data); setError(false); }
      } catch {
        if (!signal.aborted) setError(true);
        return false;
      }
    }, { interval: 3000, maxInterval: 15000 });
    let last: BluetoothProgress | undefined;
    const bluetoothPolling = startPolling(async signal => {
      try {
        const { data } = await request.get<{ data: BluetoothProgress }, { data: BluetoothProgress }>(
          '/devices/growth/bluetooth', { signal },
        );
        if (!data || !Number.isInteger(data.completed) || typeof data.waiting !== 'boolean' || !data.quota) {
          throw new Error('蓝牙进度暂不可用');
        }
        if (signal.aborted) return;
        if (last && (data.day !== last.day || data.completed !== last.completed)) growthPolling.refresh();
        last = data;
        setBluetooth(data);
        setBluetoothUnavailable(false);
      } catch {
        if (!signal.aborted) setBluetoothUnavailable(true);
        return false;
      }
    }, { interval: 1000, maxInterval: 8000 });
    return () => { bluetoothPolling.stop(); growthPolling.stop(); };
  }, [open]);
  return <Drawer title="成长面板" placement="right" size="min(440px, 100vw)" open={open} onClose={onClose}
    className="growth-drawer">
    {error && <Alert className="growth-update-warning" type="warning" title="成长数据暂时无法更新，正在重试" />}
    {growth ? <GrowthPanel growth={growth} open={open} bluetooth={bluetooth}
      bluetoothUnavailable={bluetoothUnavailable} /> : !error && <div className="growth-loading"><Spin aria-label="正在读取成长数据" /></div>}
  </Drawer>;
}

function GrowthPanel({ growth, open, bluetooth, bluetoothUnavailable }: {
  growth: Growth; open: boolean; bluetooth: BluetoothProgress | null; bluetoothUnavailable: boolean;
}) {
  const [showProgress, setShowProgress] = useState(false);
  const { points, todayPoints, records, dailyLimit, maxPoints, stages, stageIndex, tasks } = growth;
  const current = stages[stageIndex];
  const next = stages[stageIndex + 1];
  const stageEnd = next?.start ?? maxPoints;
  const remaining = Math.max(0, stageEnd - points);
  const stageHint = next ? `距「${next.name}」还差 ${remaining} 点` : remaining ? `距满值还差 ${remaining} 点` : '已达满值';
  const stageProgress = Math.max(0, Math.min(1, (points - current.start) / Math.max(1, stageEnd - current.start)));
  const totalProgress = Math.max(0, Math.min(1, points / Math.max(1, maxPoints)));

  return <div className="growth-panel" data-open={open}>
      <section className="growth-bond" aria-labelledby="growth-bond">
        <div className="growth-heading">
          <h3 id="growth-bond">亲密度</h3>
          <Button type="text" size="small" className="growth-roadmap-toggle" aria-expanded={showProgress}
            aria-controls="growth-roadmap" onClick={() => setShowProgress(value => !value)}>
            成长进度 <DownOutlined aria-hidden="true" />
          </Button>
        </div>
        <div className="growth-stage">
          <strong className="growth-stage-name">{open ? <BlurText key={current.start} text={current.name} /> : current.name}</strong>
          <div className="growth-score" aria-live="polite">
            <span className="growth-score-value"><CountUp value={points} active={open} /></span>
            <span className="growth-readable">{points}</span><span className="growth-score-unit">点</span>
          </div>
        </div>
        <div className="growth-track growth-stage-track" role="progressbar" aria-label={`${current.name}阶段进度`}
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(stageProgress * 100)} aria-valuetext={stageHint}>
          <span style={{ transform: `scaleX(${stageProgress})` }} />
        </div>
        <p className="growth-stage-hint">{stageHint}</p>
        <div id="growth-roadmap" className="growth-roadmap" hidden={!showProgress}>
          <div className="growth-heading"><strong>总进度</strong><span>{points} / {maxPoints} 点</span></div>
          <div className="growth-track" role="progressbar" aria-label="亲密度总进度"
            aria-valuemin={0} aria-valuemax={maxPoints} aria-valuenow={points}>
            <span style={{ transform: `scaleX(${totalProgress})` }} />
          </div>
          <ol className="growth-scale" style={{ gridTemplateColumns: `repeat(${stages.length + 1}, minmax(0, 1fr))` }}>
            {stages.map((stage, index) => <li key={stage.start}
              aria-current={index === stageIndex ? 'step' : undefined} data-reached={index <= stageIndex}>
              <span>{stage.name}</span><small>{stage.start}</small>
            </li>)}
            <li data-reached={points >= maxPoints}><span>满值</span><small>{maxPoints}</small></li>
          </ol>
        </div>
      </section>
      <section className="growth-details" aria-labelledby="growth-tasks">
        <div className="growth-heading"><h3 id="growth-tasks">今日任务</h3><span className="growth-daily">已得 {todayPoints} / {dailyLimit} 点</span></div>
        <ul className="growth-tasks">{tasks.map(([name, rule, taskProgress, taskQuota]) => {
          const isBluetooth = name === '蓝牙控制移动';
          const progress = isBluetooth ? bluetooth?.progress ?? taskProgress : taskProgress;
          const quota = isBluetooth ? bluetooth?.quota ?? taskQuota : taskQuota;
          const label = name === '一起听歌' ? progress.replace(/^今日\s*\d+\s*首\s*·\s*/, '') : progress;
          const complete = quota?.complete ?? (['已完成', '已加分'].includes(label) || label.startsWith('已达上限'));
          return <li key={name}>
            <div className="growth-task-name"><strong>{name}</strong><p>{rule}</p></div>
            <div className="growth-task-progress">
              <span className="growth-task-status" data-complete={complete}>{label}</span>
              {quota?.detail && <small>{quota.detail}</small>}
              {isBluetooth && !complete && (bluetoothUnavailable || bluetooth?.waiting) && <small>等待设备上报</small>}
            </div>
          </li>;
        })}</ul>
      </section>
      <section className="growth-details" aria-labelledby="growth-records">
        <h3 id="growth-records">最近成长记录</h3>
        {!records.length && <p>完成首次对话后，这里会显示加分记录。</p>}
        <ul className="growth-records">{records.slice(0, 5).map(record => <li className="growth-record" key={record.id}>
          <div><strong>{record.reason}</strong><time dateTime={record.time}>{new Date(record.time).toLocaleString('zh-CN', recordDate)}</time></div>
          <strong className="growth-earned">+{record.points}</strong>
        </li>)}</ul>
      </section>
    </div>;
}
