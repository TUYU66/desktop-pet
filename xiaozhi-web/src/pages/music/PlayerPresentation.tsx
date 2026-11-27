import { Button, Dropdown } from 'antd';
import { CustomerServiceOutlined } from '@ant-design/icons';
import { useEffect, useState, type ReactNode } from 'react';
import ClickSpark from '../../components/react-bits/ClickSpark';
import GlareHover from '../../components/react-bits/GlareHover';
import TiltedCard from '../../components/react-bits/TiltedCard';
import { useModeTheme } from '../../store/modeTheme';
import type { PlaybackMode, PlayerState } from './PlayerControls';
import { albumCover } from './lyrics';
import './player-presentation.css';

const modes = [
  { key: 'sequence', label: '顺序播放', path: 'M3 5h16M3 11h11M3 17h7M15 14l6 4-6 4z' },
  { key: 'shuffle', label: '随机播放', path: 'M3 6h2c4 0 5 4 6 5M3 18h2c5 0 8-12 13-12h3m-3-3 3 3-3 3M13 14c2 3 3 4 5 4h3m-3-3 3 3-3 3' },
  { key: 'single', label: '单曲循环', path: 'M3 11V9a3 3 0 0 1 3-3h14m-3-3 3 3-3 3M21 13v2a3 3 0 0 1-3 3H4m3 3-3-3 3-3M10.5 11l2-1.5v5' },
] as const;

function ModeIcon({ path }: { path: string }) {
  return <svg aria-hidden="true" focusable="false" width="20" height="20" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={path} /></svg>;
}

export function ModePicker({ value = 'sequence', disabled, onChange }: {
  value?: PlaybackMode; disabled: boolean; onChange: (mode: PlaybackMode) => void;
}) {
  const selected = modes.find(m => m.key === value) || modes[0];
  return <Dropdown trigger={['click']} disabled={disabled} menu={{
    selectable: true, selectedKeys: [value], onClick: ({ key }) => onChange(key as PlaybackMode),
    items: modes.map(m => ({ key: m.key, label: <span role="img" aria-label={m.label} title={m.label} className="transport-symbol"><ModeIcon path={m.path} /></span> })),
  }}><Button disabled={disabled} title={selected.label} icon={<ModeIcon path={selected.path} />}
    aria-label={`播放模式：${selected.label}，点击切换`} /></Dropdown>;
}

const pet = import.meta.env.BASE_URL + 'music-companion.webp';
const restingPet = <img className="resting-music-pet" src={pet} alt="戴着耳机的小机器人" />;

export function PlaybackSparks({ children }: { children: ReactNode }) {
  const color = useModeTheme(state => state.mode.ink);
  return <ClickSpark className="music-control-sparks" style={{ height: 'auto' }}
    sparkColor={color} sparkCount={6} sparkSize={7} sparkRadius={29} sparkWidth={1.4} duration={380}
    triggerSelector='button[data-playback-control]:enabled:not([aria-disabled="true"])'>
    {children}
  </ClickSpark>;
}

export function PetArtwork({ player, tilted = false }: { player?: PlayerState; tilted?: boolean }) {
  const artwork = player && ['loading', 'playing', 'paused'].includes(player.state)
    ? <PlaybackArtwork player={player} /> : restingPet;
  return tilted ? <TiltedCard>{artwork}</TiltedCard> : artwork;
}

function PlaybackArtwork({ player }: { player: PlayerState }) {
  const started = player.state === 'playing' || (player.state === 'paused' && player.position > 0);
  const [hasPlayed, setHasPlayed] = useState(started);
  useEffect(() => { if (started) setHasPlayed(true); }, [started]);
  const url = albumCover(player.cover);
  const [covers, setCovers] = useState({ current: '', previous: '' });
  useEffect(() => {
    let cancelled = false;
    function show(next: string) {
      if (!cancelled) setCovers(old => old.current === next ? old : { previous: old.current, current: next });
    }
    if (url) {
      const image = new Image();
      image.src = url;
      image.decode().then(() => show(url), () => show(''));
    } else if (player.state !== 'loading') {
      show('');
    }
    return () => { cancelled = true; };
  }, [url, player.state]);
  if (!started && !hasPlayed) return restingPet;
  return <span className="album-companion companion-art" role="img" aria-label="抱着专辑的小机器人">
    <span className="album-jacket"><CustomerServiceOutlined />
      {covers.current && covers.previous && <img src={covers.previous} alt="" />}
      {covers.current && <img key={covers.current} className="album-cover-incoming" src={covers.current} alt="" />}
      <GlareHover />
    </span>
    <span className="album-pet-head" style={{ backgroundImage: `url(${pet})` }} /><i /><i />
  </span>;
}
