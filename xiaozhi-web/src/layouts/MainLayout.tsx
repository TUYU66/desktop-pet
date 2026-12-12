import { Outlet, Link, useNavigate, useLocation } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { App, Layout, Menu, Button, Dropdown, Badge } from 'antd';
import { CheckOutlined, DownOutlined, CustomerServiceOutlined, HomeOutlined, SettingOutlined, CloudUploadOutlined, MenuFoldOutlined, MenuUnfoldOutlined, LogoutOutlined, MessageOutlined, IdcardOutlined, RobotOutlined, BulbOutlined, ClockCircleOutlined, BookOutlined } from '@ant-design/icons';
import { useUserStore } from '../store/userStore';
import { useAppStore } from '../store/appStore';
import { getReminders } from '../api/reminder';
import type { ReminderPage } from '../api/reminder';
import { getBotConfig } from '../api/user';
import { ChatAvatar } from '../components/ChatAvatar';
import { avatarUpdatedEvent } from '../components/avatarImage';
import ReminderPopup from './ReminderPopup';
import { isActiveReminderRound, validPopupPage } from './reminderPopupState';
import request from '../api/request';
import { startPolling } from '../utils/polling';
import MotionPage from '../components/motion/MotionPage';

import { modes, studyExitNotice, useModeTheme } from '../store/modeTheme';

type BatteryState = { percent: number; millivolts: number; low: boolean };
export default function MainLayout() {
  const { message, modal } = App.useApp();
  const { mode, selectMode, saving, studyResumeDeadline, chatResumeDeadline } = useModeTheme();
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [resumeSeconds, setResumeSeconds] = useState({ study: 0, chat: 0 });
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const user = useUserStore(s => s.user);
  const accountName = user?.nickname || user?.username || '我的账号';
  const [accountAvatar, setAccountAvatar] = useState('');
  const logout = useUserStore(s => s.logout);
  const collapsed = useAppStore(s => s.collapsed);
  const toggleCollapsed = useAppStore(s => s.toggleCollapsed);
  const [battery, setBattery] = useState<BatteryState | null>(null);
  const [unansweredCount, setUnansweredCount] = useState(0);
  const [reminderPage, setReminderPage] = useState<ReminderPage | null>(null);
  const [popupState, setPopupState] = useState<{ page: ReminderPage; onlineDeviceIds: string[] } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const acceptSavedAvatar = (event: Event) => {
      if (!(event instanceof CustomEvent) || typeof event.detail?.userAvatar !== 'string') return;
      controller.abort();
      setAccountAvatar(event.detail.userAvatar);
    };
    window.addEventListener(avatarUpdatedEvent, acceptSavedAvatar);
    void getBotConfig(controller.signal).then(({ data }) => {
      if (!controller.signal.aborted && typeof data?.userAvatar === 'string') setAccountAvatar(data.userAvatar);
    }).catch(() => { /* Keep the default avatar if the profile cannot be read. */ });
    return () => {
      controller.abort();
      window.removeEventListener(avatarUpdatedEvent, acceptSavedAvatar);
    };
  }, []);
  useEffect(() => {
    if (!modeMenuOpen || (studyResumeDeadline === null && chatResumeDeadline === null)) {
      setResumeSeconds({ study: 0, chat: 0 });
      return;
    }
    let timer: number | undefined;
    const tick = () => {
      const now = performance.now();
      const study = Math.max(0, Math.ceil(((studyResumeDeadline ?? now) - now) / 1000));
      const chat = Math.max(0, Math.ceil(((chatResumeDeadline ?? now) - now) / 1000));
      setResumeSeconds(current => current.study === study && current.chat === chat ? current : { study, chat });
      if (study || chat) timer = window.setTimeout(tick, 250);
    };
    tick();
    return () => window.clearTimeout(timer);
  }, [modeMenuOpen, studyResumeDeadline, chatResumeDeadline]);
  useEffect(() => {
    let mounted = true;
    const loadBattery = async (signal: AbortSignal) => {
      try {
        const result = await request.get('/devices/panel', { signal });
        const selected = result.data?.selected;
        const chassis = selected?.chassis;
        const percent = chassis?.batteryPercent;
        if (mounted && !signal.aborted && !document.hidden) setBattery(selected?.online && chassis?.connected && chassis?.statusValid && Number.isFinite(percent) && percent >= 0 && percent <= 100 && Number.isFinite(chassis.batteryMv) && chassis.batteryMv > 0
          ? { percent, millivolts: chassis.batteryMv, low: !!chassis.lowBattery } : null);
      } catch { if (mounted && !signal.aborted) setBattery(null); return false; }
    };
    const loadUnanswered = async (signal: AbortSignal) => {
      const current = () => mounted && !signal.aborted && !document.hidden;
      try {
        const { data: page } = await getReminders(signal);
        if (!current()) return;
        if (!validPopupPage(page)) throw new Error('提醒状态尚待核实');
        setUnansweredCount(page.unansweredCount);
        setReminderPage(page);
        if (!page.items.some(item => isActiveReminderRound(item, page.serverNow))) {
          setPopupState(null);
          return;
        }
        const sampledAt = performance.now();
        const { data: onlineDeviceIds } = await request.get<unknown, { data: string[] }>('/devices/connections', { signal });
        if (!current()) return;
        if (!Array.isArray(onlineDeviceIds) || !onlineDeviceIds.every(id => typeof id === 'string' && id.length > 0))
          throw new Error('设备连接尚待核实');
        setPopupState({ page: { ...page, serverNow: page.serverNow + performance.now() - sampledAt }, onlineDeviceIds });
      } catch {
        if (current()) setPopupState(null);
        return false;
      }
    };
    const modePolling = startPolling(useModeTheme.getState().refresh, { interval: 2000, maxInterval: 15000 });
    const batteryPolling = startPolling(loadBattery, { interval: 10000, maxInterval: 60000 });
    // Reminder latency is unchanged; only failed reads back off.
    const reminderPolling = startPolling(loadUnanswered, { interval: 3000, maxInterval: 15000 });
    const acceptReminderState = () => reminderPolling.refresh();
    const clearHiddenPopup = () => { if (document.hidden) setPopupState(null); };
    window.addEventListener('xiaozhi:reminders-state', acceptReminderState);
    document.addEventListener('visibilitychange', clearHiddenPopup);
    return () => {
      mounted = false;
      modePolling.stop();
      batteryPolling.stop();
      reminderPolling.stop();
      window.removeEventListener('xiaozhi:reminders-state', acceptReminderState);
      document.removeEventListener('visibilitychange', clearHiddenPopup);
    };
  }, []);
  const items = [
    { key: '/', icon: <HomeOutlined />, label: <Link to="/">概览</Link> },
    { key: '/experience', icon: <BookOutlined />, label: <Link to="/experience">陪伴经历</Link> },
    { key: '/chat', icon: <MessageOutlined />, label: <Link to="/chat">聊天室</Link> },
    { key: '/memory', icon: <BulbOutlined />, label: <Link to="/memory">长期记忆</Link> },
    { key: '/reminders', icon: <Badge count={unansweredCount} size="small" offset={[2, 0]}><ClockCircleOutlined /></Badge>, label: <Link to="/reminders">日程提醒</Link> },
    { key: '/music', icon: <CustomerServiceOutlined />, label: <Link to="/music">音乐空间</Link> },
    { key: '/settings', icon: <SettingOutlined />, label: <Link to="/settings">桌面宠物设置</Link> },
  ];
  const canLeave = () => window.dispatchEvent(new Event('xiaozhi:before-leave', { cancelable: true }));
  const guardedNavigate = (path: string) => { if (canLeave()) navigate(path); };
  const accountItems = [
    { key: 'account', icon: <IdcardOutlined />, label: '账号管理', onClick: () => guardedNavigate('/account') },
    { key: 'ota', icon: <CloudUploadOutlined />, label: '固件管理', onClick: () => guardedNavigate('/ota') },
    { key: 'logout', icon: <LogoutOutlined />, label: '退出登录', onClick: () => { if (canLeave()) { logout(); navigate('/login'); } } },
  ];
  return <Layout hasSider className="app-shell"><a className="skip-link" href="#main-content">跳到主要内容</a>
    <ReminderPopup snapshot={popupState} />
    <Layout.Sider className="app-sidebar" width={224} collapsed={collapsed} theme="light" trigger={null}>
      <div className="brand">
        <span className="brand-mark"><RobotOutlined /></span>
        {!collapsed && <div><strong>桌面宠物</strong><small>我的桌面伙伴</small></div>}
      </div>
      {!collapsed && <div className="nav-caption">日常空间</div>}
      <Menu mode="inline" selectedKeys={[pathname]} items={items} />
      {!collapsed && <div className="sidebar-note">聊聊天，也照顾好每一天。</div>}
    </Layout.Sider>
    <Layout className="workspace-body">
      <Layout.Header className={`app-header mode-header${pathname === '/chat' ? ' is-chat-header' : ''}`}>
        <div className="header-location"><Button type="text" aria-label={collapsed ? '展开导航' : '收起导航'} icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />} onClick={toggleCollapsed} /><span>{{ '/': '概览', '/experience': '陪伴经历', '/chat': '聊天室', '/memory': '长期记忆', '/reminders': '日程提醒', '/music': '音乐空间', '/settings': '桌面宠物设置', '/ota': '固件管理' }[pathname] || '账号与设备'}</span></div>
        {pathname === '/chat' && <div id="chat-header-slot" className="chat-header-slot" />}
        <div className="header-actions">
          <Dropdown open={modeMenuOpen} onOpenChange={setModeMenuOpen} trigger={['click']} placement="bottomRight" autoFocus menu={{
            selectable: true,
            selectedKeys: [mode.value],
            items: modes.map(item => {
              const seconds = item.value === 'study' ? resumeSeconds.study : item.value === 'chat' ? resumeSeconds.chat : 0;
              return {
                key: item.value,
                label: item.label,
                icon: <span className="mode-swatch" style={{ backgroundColor: item.accent }} />,
                extra: item.value === mode.value ? <CheckOutlined /> : seconds > 0
                  ? <span className="mode-resume-countdown" role="timer">剩余 {seconds} 秒可恢复</span> : undefined,
              };
            }),
            onClick: async ({ key }) => {
                setModeMenuOpen(false);
                try {
                  await selectMode(key, async prompt => await modal.confirm({
                    title: prompt ?? `离开专注模式，切换到${modes.find(item => item.value === key)?.label}？`,
                    content: studyExitNotice, okText: '确认切换', cancelText: '留在专注模式',
                  }));
                }
                catch { message.error('模式切换未确认，请稍后重试'); }
              },
          }}>
            <Button loading={saving} className="workspace-mode-button" aria-expanded={modeMenuOpen} aria-haspopup="menu" aria-label={`当前模式：${mode.label}，切换模式`}>
              <span className="mode-swatch" aria-hidden="true" /><span>{mode.label}</span><DownOutlined />
            </Button>
          </Dropdown>
          <div className={`header-battery${battery?.low ? ' is-low' : ''}`} title={battery ? `${battery.percent}% · ${(battery.millivolts / 1000).toFixed(2)} V（电压估算）` : '设备电量暂不可用'} aria-label={battery ? `当前电量 ${battery.percent}%` : '电量暂不可用'}><span className="header-battery-icon" aria-hidden="true">{battery && <span style={{ width: `${battery.percent}%` }} />}</span><span>{battery ? `${battery.percent}%` : '电量 --'}</span></div>
          <Dropdown menu={{ items: accountItems }} placement="bottomRight" trigger={['click']}>
            <Button type="text" className="account-button" aria-label={`${accountName}，账号菜单`}>
              <ChatAvatar value={accountAvatar} size={26} /><span className="account-name">{accountName}</span>
            </Button>
          </Dropdown>
        </div>
      </Layout.Header>
      <Layout.Content id="main-content" tabIndex={-1} className="app-content"><MotionPage key={pathname}><Outlet context={{ mode: mode.value, reminderPage }} /></MotionPage></Layout.Content>
    </Layout>
  </Layout>;
}
