import request from '../api/request';
import { create } from 'zustand';

export const modes = [
  { value: 'standard', label: '标准模式', accent: '#BCBCBC', ink: '#414141', onAccent: '#292929', tint: '#E9E9E9' },
  { value: 'study', label: '专注模式', accent: '#658AE4', ink: '#34549B', onAccent: '#101A30', tint: '#E9EFFB' },
  { value: 'music', label: '音乐模式', accent: '#7953B1', ink: '#654295', onAccent: '#ffffff', tint: '#EFEAF6' },
  { value: 'chat', label: '闲聊模式', accent: '#BB5799', ink: '#913D74', onAccent: '#100B0F', tint: '#F7EAF3' },
];
export const studyExitNotice = '60 秒内返回可保留专注进度。返回后计时保持暂停，点击「继续」后恢复。';
type Mode = typeof modes[number];
type Topic = { title: string; since: number; revision: number };
type Snapshot = { mode: string; revision: number; topic?: Topic | null; chatSince?: number; serverNow?: number; studyResumeUntil?: number | null };
type ModeStore = {
  mode: Mode;
  revision: number;
  topic: Topic | null;
  chatSince: number | null;
  studyResumeDeadline: number | null;
  saving: boolean;
  refresh: (signal: AbortSignal) => Promise<void>;
  selectMode: (value: string, confirmStudyExit: (prompt?: string) => PromiseLike<boolean> | boolean) => Promise<void>;
};
export const useModeTheme = create<ModeStore>((set, get) => {
  let lastServerSample = 0;
  const accept = (data: Snapshot) => {
    const mode = modes.find(item => item.value === data?.mode);
    if (!mode || !Number.isSafeInteger(data.revision)) throw new Error('模式响应无效');
    const { revision } = get();
    const { serverNow, studyResumeUntil } = data;
    if (data.revision < revision || (data.revision === revision && serverNow !== undefined && serverNow < lastServerSample)) return;
    lastServerSample = serverNow ?? 0;
    const studyResumeDeadline = typeof serverNow === 'number' && typeof studyResumeUntil === 'number' && studyResumeUntil > serverNow
      ? performance.now() + (studyResumeUntil - serverNow) : null;
    set({ mode, revision: data.revision,
      topic: data.mode === 'chat' && data.topic?.revision === data.revision ? data.topic : null,
      chatSince: data.mode === 'chat' && typeof data.chatSince === 'number' && Number.isSafeInteger(data.chatSince) && data.chatSince > 0
        ? data.chatSince : null,
      studyResumeDeadline });
  };
  return {
    mode: modes[0], revision: -1, topic: null, chatSince: null, studyResumeDeadline: null, saving: false,
    async refresh(signal) {
      const result = await request.get('/devices/mode', { signal });
      if (!signal.aborted) accept(result.data);
    },
    async selectMode(value, confirmStudyExit) {
      if (get().saving || get().mode.value === value) return;
      set({ saving: true });
      try {
        let result = await request.put('/devices/mode', { mode: value });
        if (result.data?.confirmation) {
          const confirmation = result.data.confirmation;
          const prompt = typeof result.data.prompt === 'string' ? result.data.prompt : undefined;
          if (!await confirmStudyExit(prompt)) return;
          result = await request.put('/devices/mode', { mode: value, confirmation });
        }
        accept(result.data);
      } finally { set({ saving: false }); }
    },
  };
});
