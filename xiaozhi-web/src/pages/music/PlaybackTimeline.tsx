import { Slider } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { PlayerState, Source } from './PlayerControls';
import { playbackClock } from './usePlaybackSeconds';

export default function PlaybackTimeline({ state, source, deviceId, seconds, disabled, onSeek }:
  { state: PlayerState; source: Source; deviceId: string; seconds: number; disabled: boolean;
    onSeek: (trackId: string, position: number) => Promise<unknown> }) {
  const [draft, setDraft] = useState<number | null>(null);
  const target = useRef<string | null>(null);
  const trackId = state.trackId;
  const identity = JSON.stringify([deviceId, source, trackId]);
  const duration = (state.durationMs || 0) / 1000;
  const position = draft ?? Math.min(seconds, duration || 1);
  const unavailable = disabled || !deviceId || !trackId || !duration || state.state === 'loading';
  useEffect(() => { target.current = null; setDraft(null); }, [identity]);

  return <div className="music-timeline">
    <Slider key={identity} ariaLabelForHandle="歌曲播放进度" ariaValueTextFormatterForHandle={playbackClock}
      min={0} max={duration || 1} step={.1} value={position} disabled={unavailable}
      tooltip={{ formatter: value => playbackClock(value ?? 0) }}
      onChange={value => { target.current ??= identity; setDraft(value); }}
      onChangeComplete={async value => {
        const sameTrack = target.current === identity;
        target.current = null;
        if (unavailable || !trackId || !sameTrack) { setDraft(null); return; }
        try { await onSeek(trackId, value); }
        finally { setDraft(null); }
      }} />
    <div><span>{playbackClock(draft ?? seconds)}</span><span>{duration ? playbackClock(duration) : '时长读取中'}</span></div>
  </div>;
}
