import PageDoodle from '../../components/PageDoodle';
import { useState, useEffect, useCallback } from 'react';
import { Alert, Card, Input, Button, App, Spin, Form, Radio, Space, Typography } from 'antd';
import { getBotConfig, saveBotConfig } from '../../api/user';
import useUnsavedChanges from '../../hooks/useUnsavedChanges';
import VolumeControl from './VolumeControl';
import WakeWordSettings from './WakeWordSettings';
import AvatarSettings from '../../components/AvatarSettings';
import './settings.css';

interface RoleItem {
  id: string;
  name: string;
  prompt?: string;
  style?: string;
  userName?: string;
  wakeWords?: string;
}
interface ProfileForm { name: string; style: string; userName: string }

type Personality = { id: string; name: string; legacyName: string; description: string };

export default function Settings({ onSetupComplete }: { onSetupComplete?: () => void }) {
  const [form] = Form.useForm<ProfileForm>();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [avatarDirty, setAvatarDirty] = useState(false);
  const [wakeDirty, setWakeDirty] = useState(false);
  useUnsavedChanges(dirty || avatarDirty || wakeDirty);
  const [loadFailed, setLoadFailed] = useState(false);
  const [personalities, setPersonalities] = useState<Personality[]>([]);
  const { message } = App.useApp();

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const res = await getBotConfig();
      const config = res.data;
      if (!config || typeof config !== 'object') throw new Error('角色配置未完整返回');
      const parsed: RoleItem[] = config.roles ? JSON.parse(config.roles) : [];
      if (!Array.isArray(parsed) || parsed.some(role => !role || typeof role !== 'object')) throw new Error('角色配置格式错误');
      const active = parsed.find(role => role.id === config.activeRole) || parsed[0];
      const configuredName = active ? active.name : config.name;
      const catalog: Personality[] = JSON.parse(config.personalities);
      if (!Array.isArray(catalog) || !catalog.length) throw new Error('性格目录未加载');
      const personality = catalog.find(p => p.id === active?.style || p.name === active?.style || p.legacyName === active?.style);
      setPersonalities(catalog);
      form.setFieldsValue({
        name: typeof configuredName === 'string' && configuredName.trim() ? configuredName.trim() : '桌面宠物',
        style: personality?.id,
        userName: active?.userName || '',
      });
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [form]);
  useEffect(() => { void load(); }, [load]);

  const save = async (values: ProfileForm) => {
    if (loading || loadFailed || saving) return;
    setSaving(true);
    try {
      await saveBotConfig({ name: values.name.trim(), style: values.style, userName: values.userName?.trim() || '',
        ...(onSetupComplete ? { finishPetSetup: 'true' } : {}) });
      setDirty(false);
      message.success(onSetupComplete ? '宠物配置已保存' : '配置已保存，当前交互结束后应用');
      onSetupComplete?.();
    } catch (error) {
      message.error(error instanceof Error ? error.message : '保存失败，请重试');
    } finally {
      setSaving(false);
    }
  };

  return <div className="settings-page page-width">
    <div className="page-heading"><div><h1>{onSetupComplete ? '首次配置桌面宠物' : '桌面宠物设置'}{!onSetupComplete && <PageDoodle kind="settings" />}</h1></div></div>
    {loading && <Spin />}
    {loadFailed && <Alert type="error" title="无法读取配置"
      description="请检查管理后端是否启动。加载成功后才能编辑，避免覆盖原有配置。"
      action={<Button onClick={load}>重新加载</Button>} />}
      <Card className="settings-card" title="宠物配置" style={{ display: loading || loadFailed ? 'none' : undefined }}>
        <Form form={form} layout="vertical" onFinish={save} disabled={saving} onValuesChange={() => setDirty(true)} scrollToFirstError autoComplete="off">
          <div className="pet-name-fields"><Form.Item name="name" label="宠物名字" extra="设备唤醒词可在设置页单独设置。" rules={[{ required: true, whitespace: true, message: '请输入名字' }]}>
            <Input autoComplete="off" maxLength={30} />
          </Form.Item>
          <Form.Item name="userName" label="宠物对你的称呼" rules={onSetupComplete ? [{ required: true, whitespace: true, message: '请填写宠物对你的称呼' }] : undefined}><Input autoComplete="off" maxLength={30} /></Form.Item>
          </div>
          <Form.Item name="style" label="宠物性格" rules={[{ required: true, message: '请选择宠物性格' }]}>
            <Radio.Group className="pet-personalities">
              {personalities.map(p => <Radio key={p.id} value={p.id}>
                <strong>{p.name}</strong><small>{p.description}</small>
              </Radio>)}
            </Radio.Group>
          </Form.Item>
          <Space wrap><Button type="primary" htmlType="submit" loading={saving}>{onSetupComplete ? '保存并进入概览' : '保存配置'}</Button>
            {dirty && <Typography.Text type="secondary">有未保存的修改</Typography.Text>}</Space>
        </Form>
        {!onSetupComplete && <div className="settings-inline-grid">
          <WakeWordSettings onDirtyChange={setWakeDirty} />
          <VolumeControl />
        </div>}
      </Card>
    {!onSetupComplete && <AvatarSettings onDirtyChange={setAvatarDirty} />}
  </div>;
}
