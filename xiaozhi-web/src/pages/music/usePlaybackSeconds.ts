import { useEffect, useState } from 'react';
import type { PlayerState } from './PlayerControls';

export const playbackClock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

export function usePlaybackSeconds(state?: PlayerState) {
  const [seconds, setSeconds] = useState(state?.position || 0);
  const duration = (state?.durationMs || 0) / 1000;
  useEffect(() => {
    const at = performance.now(), position = state?.position || 0;
    const update = () => setSeconds(Math.min(duration || Infinity, position + (state?.state === 'playing' ? (performance.now()-at)/1000 : 0)));
    update();
    if (state?.state !== 'playing') return;
    const timer = setInterval(update, 200); return () => clearInterval(timer);
  }, [state, duration]);
  return seconds;
}
