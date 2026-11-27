import { usePlaybackSeconds } from './usePlaybackSeconds';
import { Button, Slider, Space } from 'antd';
import { PauseOutlined, CaretRightFilled, StepBackwardOutlined, StepForwardOutlined } from '@ant-design/icons';
import { useEffect, useState } from 'react';
import BlurText from '../../components/react-bits/BlurText';
import LyricsPanel from './LyricsPanel';
import { ModePicker, PetArtwork, PlaybackSparks } from './PlayerPresentation';
import PlaybackTimeline from './PlaybackTimeline';

export type Source = 'local' | 'netease';
export type PlaybackMode = 'sequence' | 'shuffle' | 'single';
export type PlayerState = { state: string; trackId: string | null; name: string; title: string; artist: string;
  volume: number; position: number; error: string; durationMs?: number; cover?: string; album?: string; mode?: PlaybackMode };
export type Status = PlayerState & { source?: Source; players?: Record<Source, PlayerState> };
export const labels: Record<string, string> = { stopped: '已停止', loading: '准备播放', playing: '正在播放', paused: '已暂停', error: '播放失败' };
export type Control = (action: string, source: Source, trackId?: string, volume?: number, mode?: PlaybackMode, position?: number) => Promise<void>;

export default function PlayerControls({ source, state, deviceId, connectionUnknown, busy, preparing, canCancel = false, canStart, control }:
  { source: Source; state?: PlayerState; deviceId: string; connectionUnknown: boolean; busy: boolean; preparing: boolean; canCancel?: boolean; canStart: boolean; control: Control }) {
  const [volumeDraft, setVolumeDraft] = useState<number | null>(null);
  const seconds = usePlaybackSeconds(state);
  useEffect(() => { setVolumeDraft(null); }, [deviceId, state?.volume]);
  const loadingPlayback = preparing || state?.state === 'loading';
  const canPause = loadingPlayback || state?.state === 'playing';
  const playLabel = loadingPlayback ? '取消播放准备' : canPause ? '暂停' : state?.trackId ? state.state === 'stopped' ? '重新播放' : '继续播放' : '播放';
  const trackTitle = state?.title || state?.name;
  return <div className="music-player-details"><section className="music-player" aria-label={source === 'local' ? '本地歌曲播放控制' : '网易云播放控制'}>
    <div className="music-artwork">
      <PetArtwork player={state} tilted />
    </div>
    <div className="music-current">{deviceId && <span className="music-playback-label">{state?.state === 'playing' && <span className="music-equalizer" aria-hidden="true"><i /><i /><i /><i /></span>}{labels[state?.state || 'stopped']}{state?.trackId ? ` · ${source === 'local' ? '本地歌曲' : '网易云'}` : ''}</span>}
      <h2>{!deviceId ? connectionUnknown ? '连接状态待确认' : '设备未连接'
        : trackTitle && state?.trackId ? <BlurText key={`${state.trackId}:${trackTitle}`} text={trackTitle} />
        : trackTitle || '选一首喜欢的歌'}</h2>
      <p>{deviceId ? state?.name ? `${state.artist || '未知演唱者'}${state.album ? ' · '+state.album : ''}` : '选择下方歌曲，在桌面宠物上播放' : connectionUnknown ? '刷新音乐空间可重新检查连接。' : '连接桌面宠物后播放'}</p>
      {state?.trackId && <PlaybackTimeline state={state} deviceId={deviceId} source={source}
        seconds={seconds} disabled={busy || loadingPlayback}
        onSeek={(trackId, position) => control('seek', source, trackId, undefined, undefined, position)} />}
      <PlaybackSparks><Space wrap className="library-transport">
        <Button data-playback-control aria-label="上一首" icon={<StepBackwardOutlined />} disabled={busy || !deviceId || !state?.trackId} onClick={() => void control('previous', source)} />
        <Button data-playback-control type="primary" shape="circle" size="large" aria-label={playLabel} title={playLabel}
          disabled={busy && !(canPause && canCancel) || !deviceId || (!canPause && !state?.trackId && !canStart)}
          icon={canPause ? <PauseOutlined /> : <CaretRightFilled />}
          onClick={() => void control(canPause ? 'pause' : state?.trackId ? 'resume' : 'play', source)} />
        <Button data-playback-control aria-label="下一首" icon={<StepForwardOutlined />} disabled={busy || !deviceId || !state?.trackId} onClick={() => void control('next', source)} />
      </Space></PlaybackSparks>
      {state?.error && <p role="alert" className="music-error">{state.error}</p>}
    </div>
    <div className="music-device">
      <span>播放模式</span>
      <ModePicker value={state?.mode} disabled={busy || !deviceId} onChange={mode => void control('mode', source, undefined, undefined, mode)} />
      <label id={`music-volume-${source}`}>音乐音量 · {volumeDraft ?? state?.volume ?? 70}%</label>
      <Slider ariaLabelledByForHandle={`music-volume-${source}`} min={0} max={100} value={volumeDraft ?? state?.volume ?? 70}
        disabled={busy || !deviceId} onChange={setVolumeDraft} onChangeComplete={async value => {
          await control('volume', source, undefined, value); setVolumeDraft(null);
        }} />
    </div>
  </section>{state?.trackId && <LyricsPanel source={source} trackId={state.trackId} seconds={seconds} />}</div>;
}
