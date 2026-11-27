import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { PointerEvent, ReactNode } from 'react';
import { Alert, Button } from 'antd';
import { BellOutlined, CommentOutlined, CustomerServiceOutlined, EllipsisOutlined, MessageOutlined, ReadOutlined } from '@ant-design/icons';
import request from '../../api/request';
import { startPolling } from '../../utils/polling';
import './companion-experience.css';

type Experience = {
  activity: {
    turns: number;
    songs: number;
    studies: number;
    studyElapsedMs: number;
    studiesWithoutDuration: number;
  };
  reminders: number;
};

const number = new Intl.NumberFormat('zh-CN');

export default function CompanionExperience() {
  const [experience, setExperience] = useState<Experience | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const polling = startPolling(async signal => {
      try {
        const { data } = await request.get<unknown, { data: Experience }>('/devices/companion-experience', { signal });
        const activity = data?.activity;
        if (!activity || [activity.turns, activity.songs, activity.studies, activity.studyElapsedMs,
          activity.studiesWithoutDuration, data.reminders].some(value => !Number.isSafeInteger(value) || value < 0)) {
          throw new Error('陪伴经历数据格式无效');
        }
        if (!signal.aborted) {
          setExperience(data);
          setFailed(false);
        }
      } catch {
        if (!signal.aborted) setFailed(true);
        return false;
      }
    }, { interval: 15000, maxInterval: 60000 });
    return () => polling.stop();
  }, [attempt]);

  const activity = experience?.activity;
  const elapsedMs = activity?.studyElapsedMs ?? 0;
  const underMinute = elapsedMs > 0 && elapsedMs < 60_000;
  const minutes = underMinute ? 1 : Math.floor(elapsedMs / 60_000);

  return <section className="page-width experience-page" aria-labelledby="experience-title">
    <header className="experience-heading">
      <h1 id="experience-title">陪伴经历</h1>
      <p>累计记录</p>
    </header>

    {failed && <Alert className="experience-error" showIcon type="warning"
      title={experience ? '暂时无法更新，继续显示上次记录' : '暂时无法读取陪伴经历'}
      action={<Button size="small" onClick={() => { setFailed(false); setAttempt(value => value + 1); }}>重试</Button>} />}
    <dl className="experience-metrics" aria-label="累计陪伴记录" aria-busy={!experience && !failed}>
      <div className="experience-feature" onPointerMove={moveSpotlight} onPointerLeave={clearSpotlight}>
        <dt><MessageOutlined aria-hidden="true" />一起聊过</dt>
        <dd className="experience-value">
          <CountValue value={activity?.turns} /><span className="experience-unit">轮对话</span>
        </dd>
        <dd className="experience-bubbles" aria-hidden="true">
          <span className="experience-bubble"><CommentOutlined /></span>
          <span className="experience-bubble"><EllipsisOutlined /></span>
        </dd>
      </div>
      <Metric className="experience-study" icon={<ReadOutlined />} title="一起专注"
        value={activity ? minutes : undefined} unit="分钟" prefix={underMinute ? '不足' : undefined}>
        {activity && <>
          完成 {number.format(activity.studies)} 段专注
          {activity.studiesWithoutDuration > 0 && <small>{number.format(activity.studiesWithoutDuration)} 段早期记录缺少时长</small>}
        </>}
      </Metric>
      <Metric icon={<CustomerServiceOutlined />} title="一起听歌" value={activity?.songs} unit="首" />
      <Metric icon={<BellOutlined />} title="日程提醒" value={experience?.reminders} unit="次" />
    </dl>
  </section>;
}

function Metric({ className = '', icon, title, value, unit, prefix, children }: {
  className?: string; icon: ReactNode; title: string; value?: number; unit: string; prefix?: string; children?: ReactNode;
}) {
  return <div className={`experience-metric ${className}`}>
    <dt><span className="experience-metric-icon" aria-hidden="true">{icon}</span>{title}</dt>
    <dd className="experience-value">
      {prefix && <span className="experience-unit">{prefix}</span>}
      <CountValue value={value} animate={!prefix} />
      <span className="experience-unit">{unit}</span>
    </dd>
    {children && <dd className="experience-metric-note">{children}</dd>}
  </div>;
}

function CountValue({ value, animate = true }: { value?: number; animate?: boolean }) {
  const display = useRef<HTMLSpanElement>(null);
  const finished = useRef(false);
  const formatted = value === undefined ? '—' : number.format(value);

  useLayoutEffect(() => {
    const element = display.current;
    if (!element || value === undefined || finished.current) return;
    if (!animate || value === 0) {
      element.textContent = number.format(value);
      finished.current = true;
      return;
    }

    const goal = value;
    const start = performance.now();
    element.textContent = '0';
    const tick = (time: number) => {
      const progress = Math.max(0, Math.min(1, (time - start) / 520));
      if (progress === 1) {
        element.textContent = number.format(goal);
        finished.current = true;
        return;
      }
      element.textContent = number.format(Math.round(goal * (1 - (1 - progress) ** 3)));
      frame = window.requestAnimationFrame(tick);
    };
    let frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [value, animate]);

  return <span className="experience-number"><span ref={display} aria-hidden="true">{formatted}</span><span className="experience-sr-only">{formatted}</span></span>;
}

function moveSpotlight(event: PointerEvent<HTMLDivElement>) {
  if (event.pointerType !== 'mouse') return;
  const card = event.currentTarget;
  const bounds = card.getBoundingClientRect();
  card.style.setProperty('--experience-spot-x', `${event.clientX - bounds.left}px`);
  card.style.setProperty('--experience-spot-y', `${event.clientY - bounds.top}px`);
}

function clearSpotlight(event: PointerEvent<HTMLDivElement>) {
  event.currentTarget.style.removeProperty('--experience-spot-x');
  event.currentTarget.style.removeProperty('--experience-spot-y');
}
