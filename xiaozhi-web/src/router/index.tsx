import { BrowserRouter, Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import { lazy, Suspense, useEffect, useState } from 'react';
import { Alert, Button, Spin } from 'antd';
import { getUserInfo } from '../api/user';
import { useUserStore } from '../store/userStore';
import MainLayout from '../layouts/MainLayout';
import LoginLayout from '../layouts/LoginLayout';
const Login = lazy(() => import('../pages/login/Login'));
const Dashboard = lazy(() => import('../pages/dashboard/Dashboard'));
const CompanionExperience = lazy(() => import('../pages/experience/CompanionExperience'));
const OtaList = lazy(() => import('../pages/ota/OtaList'));
const ChatRoom = lazy(() => import('../pages/chat/ChatRoom'));
const Settings = lazy(() => import('../pages/settings/Settings'));
const Account = lazy(() => import('../pages/account/Account'));
const MemoryList = lazy(() => import('../pages/memory/MemoryList'));
const Music = lazy(() => import('../pages/music/Music'));
const Reminders = lazy(() => import('../pages/reminders/Reminders'));

function LazyLoad({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<Spin style={{ display: 'block', margin: '200px auto' }} />}>{children}</Suspense>;
}

function AuthGuard({ children }: { children: React.ReactNode }) {
  const token = useUserStore((s) => s.token);
  if (!token) return <Navigate to="/login" replace />;
  return <PetSetupGate key={token}>{children}</PetSetupGate>;
}

function PetSetupGate({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<'loading' | 'pending' | 'ready' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);
  const navigate = useNavigate();
  useEffect(() => {
    const controller = new AbortController();
    getUserInfo(controller.signal).then(({ data }) => {
      if (!data || typeof data.petSetupPending !== 'boolean') throw new Error('账户配置状态缺失');
      if (!controller.signal.aborted) setStatus(data.petSetupPending ? 'pending' : 'ready');
    }).catch(() => { if (!controller.signal.aborted) setStatus('error'); });
    return () => controller.abort();
  }, [attempt]);
  if (status === 'ready') return <>{children}</>;
  if (status === 'pending') return <main className="onboarding-shell"><LazyLoad><Settings onSetupComplete={() => {
    navigate('/', { replace: true });
    setStatus('ready');
  }} /></LazyLoad></main>;
  if (status === 'error') return <Alert type="error" title="无法读取账户配置状态"
    action={<Button onClick={() => { setStatus('loading'); setAttempt(n => n + 1); }}>重试</Button>} />;
  return <Spin fullscreen />;
}

export default function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<LoginLayout />}>
          <Route path="/login" element={<LazyLoad><Login /></LazyLoad>} />
        </Route>
        <Route element={<AuthGuard><MainLayout /></AuthGuard>}>
          <Route path="/" element={<LazyLoad><Dashboard /></LazyLoad>} />
          <Route path="/experience" element={<LazyLoad><CompanionExperience /></LazyLoad>} />
          <Route path="/chat" element={<LazyLoad><ChatRoom /></LazyLoad>} />
          <Route path="/memory" element={<LazyLoad><MemoryList /></LazyLoad>} />
          <Route path="/music" element={<LazyLoad><Music /></LazyLoad>} />
          <Route path="/reminders" element={<LazyLoad><Reminders /></LazyLoad>} />
          <Route path="/settings" element={<LazyLoad><Settings /></LazyLoad>} />
          <Route path="/account" element={<LazyLoad><Account /></LazyLoad>} />
          <Route path="/ota" element={<LazyLoad><OtaList /></LazyLoad>} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
