import PlaylistTracks from '../music/PlaylistTracks';
import CompanionCard from '../../components/motion/CompanionCard';
import BlurText from '../../components/react-bits/BlurText';
import './conversation-card.css';
import { playbackClock, usePlaybackSeconds } from '../music/usePlaybackSeconds';
import { useEffect, useRef, useState } from 'react';
import { App, Modal, Button, Slider } from 'antd';
import { ArrowLeftOutlined, CaretRightFilled, PauseOutlined, StepBackwardFilled, StepForwardFilled, CustomerServiceOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import request from '../../api/request';
import { neteaseApi, type Playlist } from '../../api/netease';
import { albumCover } from '../music/lyrics';
import { ModePicker, PetArtwork, PlaybackSparks } from '../music/PlayerPresentation';
import LyricsPanel from '../music/LyricsPanel';
import PlaybackTimeline from '../music/PlaybackTimeline';
import { labels, type PlaybackMode, type Status } from '../music/PlayerControls';
import { startPolling } from '../../utils/polling';
import '../music/music.css';
import './music-card.css';

type Player = Status & { playlistId?: string; playlistName?: string };
type Device = { id: string; status: Player };
type Focus = { id: string; lightPlaylist: string; playbackMode: PlaybackMode };
type PlaylistPicker = { view: 'library' } | { view: 'tracks'; playlist: string };
type ControlOptions = { mode?: PlaybackMode; volume?: number; trackId?: string; playlist?: string; position?: number };

export default function MusicCard({ name, study = false, expanded = false, onGrowth }: {
  name: string; study?: boolean; expanded?: boolean; onGrowth?: () => void;
}) {
  const { message } = App.useApp();
  const [device, setDevice] = useState<Device>();
  const [focus, setFocus] = useState<Focus>();
  const [lists, setLists] = useState<Playlist[]>([]);
  const [picker, setPicker] = useState<PlaylistPicker | null>(null);
  const [localLibrary, setLocalLibrary] = useState<{ count: number; cover?: string }>();
  const [localError, setLocalError] = useState('');
  const [volumeDraft, setVolumeDraft] = useState<number | null>(null);
  const [draftMode, setDraftMode] = useState<PlaybackMode>('sequence');
  const [selected, setSelected] = useState('');
  const [error, setError] = useState('');
  const [libraryError, setLibraryError] = useState('');
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const revision = useRef(0);
  const writing = useRef(false);
  const browsingLibrary = picker?.view === 'library';
  useEffect(() => {
    if (!browsingLibrary && !(study && focus?.lightPlaylist === 'local')) return;
    const controller = new AbortController();
    setLocalError('');
    request.get('/music', { signal: controller.signal }).then(result => {
      const tracks: { cover?: string }[] = result.data.tracks;
      if (!controller.signal.aborted) setLocalLibrary({ count: tracks.length, cover: tracks.find(track => track.cover)?.cover });
    }).catch(() => { if (!controller.signal.aborted) setLocalError('本地曲库暂时无法读取'); });
    return () => controller.abort();
  }, [browsingLibrary, reload, study, focus?.lightPlaylist]);
  useEffect(() => {
    let current = true;
    async function library() {
      try {
        const account = await neteaseApi.account();
        if (!current) return;
        if (!account.loggedIn) throw new Error('登录网易云后可选择歌单');
        const rows: Playlist[] = [];
        let offset = 0;
        while (current) {
          const page = await neteaseApi.playlists(offset);
          rows.push(...page.items);
          if (!page.hasMore || page.nextOffset <= offset) break;
          offset = page.nextOffset;
        }
        if (current) { setLists(rows); setLibraryError(rows.length ? '' : '账号中暂无歌单'); }
      } catch (e) { if (current) setLibraryError(e instanceof Error ? e.message : '歌单加载失败'); }
    }
    void library();
    return () => { current = false; };
  }, [reload]);
  useEffect(() => {
    const polling = startPolling(async signal => {
      if (writing.current) return;
      const version = revision.current;
      try {
        const [status, session] = await Promise.all([request.get('/music/status', { signal }),
          study ? request.get('/devices/study', { signal }) : Promise.resolve(null)]);
        if (!signal.aborted && version === revision.current) {
          setDevice(status.data.devices[0]); setFocus(session?.data); setError('');
        }
      } catch { if (!signal.aborted) setError('播放器状态暂时无法更新'); return false; }
    }, { interval: 2000, maxInterval: 10000 });
    return () => polling.stop();
  }, [study]);

  const player = device?.status;
  const choice = study ? focus?.lightPlaylist || '' : selected || player?.playlistId || '';
  const list = lists.find(item => item.id === choice);
  const source = choice === 'local' ? 'local' : choice ? 'netease' : player?.source || 'local';
  const activePlaylist = player?.source === 'local' ? 'local' : player?.playlistId;
  const matches = !!player?.trackId && (choice ? activePlaylist === choice : !study);
  const sourceVolume = player?.players?.[source]?.volume ?? (player?.source === source ? player.volume : 70);
  const playing = matches && (player?.state === 'playing' || player?.state === 'loading');
  const seconds = usePlaybackSeconds(player);
  const position = matches ? seconds : 0;
  const duration = matches ? (player!.durationMs || 0) / 1000 : 0;
  const disabled = busy || !device || !!error;
  const execute = async (operation: () => Promise<void>) => {
    if (writing.current) return false;
    writing.current = true; revision.current++; setBusy(true);
    try { await operation(); return true; }
    catch (e) { message.error(e instanceof Error ? e.message : '操作失败'); return false; }
    finally { writing.current = false; setBusy(false); }
  };
  const choose = (id: string) => {
    if (!study) { setPicker({ view: 'tracks', playlist: id }); return; }
    setPicker(null);
    if (focus) void execute(async () => {
      const result = await request.post('/devices/study', { sessionId: focus.id, action: 'light_playlist', playlistId: id });
      setFocus(result.data);
    });
  };
  const command = (action: string, { mode, volume, trackId, playlist = choice, position }: ControlOptions = {}) => {
    if (!device || disabled || (study && playlist !== choice)) return Promise.resolve(false);
    const targetSource = action === 'seek' ? player?.source ?? source : playlist === 'local' ? 'local' : playlist ? 'netease' : source;
    return execute(async () => {
      const result = await request.post('/music/control', { deviceId: device.id, action,
        source: targetSource, volume, trackId, position,
        playlistId: action === 'play' && targetSource === 'netease' && playlist ? playlist : undefined,
        studyPlaylist: study && playlist ? playlist : undefined,
        mode: !study && action === 'play' ? (matches && playlist === choice ? player?.mode : draftMode) : mode,
      }, { timeout: 70000 });
      setDevice({ id: device.id, status: result.data });
      if (action === 'play' && result.data.state === 'error') throw new Error(result.data.error || '播放失败');
      if (!study && action === 'play' && playlist) setSelected(playlist);
    });
  };
  const viewedPlaylist = picker?.view === 'tracks' ? picker.playlist : '';
  const viewedTitle = viewedPlaylist === 'local' ? '本地歌曲' : lists.find(item => item.id === viewedPlaylist)?.name || '歌单曲目';
  const staleStudyPlaylist = study && !!viewedPlaylist && viewedPlaylist !== choice;
  const playFromPicker = async (playlist: string, trackId: string) => {
    if (await command('play', { playlist, trackId })) {
      setPicker(current => current?.view === 'tracks' && current.playlist === playlist ? null : current);
    }
  };
  const playlistPicker = <>
    <Button disabled={busy || (study && !focus)} onClick={() => setPicker({ view: 'library' })}>{study ? (choice ? '更换绑定' : '绑定纯音乐歌单') : '选择播放歌单'}</Button>
    {study && !expanded && choice && <Button disabled={busy} onClick={() => setPicker({ view: 'tracks', playlist: choice })}>查看歌单</Button>}
    <Modal open={!!picker} title={viewedPlaylist ? viewedTitle : study ? '绑定默认纯音乐歌单' : '选择播放歌单'}
      width={viewedPlaylist ? 660 : 520} footer={null} onCancel={() => setPicker(null)}>
      {viewedPlaylist ? <>
        {!study && <div className="overview-playlist-toolbar">
          <Button autoFocus icon={<ArrowLeftOutlined />} disabled={busy} onClick={() => setPicker({ view: 'library' })}>返回歌单</Button>
          <Button disabled={busy} onClick={() => { setSelected(viewedPlaylist); setPicker(null); }}>选用歌单</Button>
        </div>}
        {(error || !device || staleStudyPlaylist) && <p role="status" className="music-hint">
          {staleStudyPlaylist ? '纯音乐歌单已变更，请重新打开查看。' : error || '连接桌面宠物后即可播放。'}</p>}
        <div className="overview-playlist-tracks">
          <PlaylistTracks key={viewedPlaylist} playlist={viewedPlaylist} state={activePlaylist === viewedPlaylist ? player : undefined}
            disabled={disabled || staleStudyPlaylist} play={id => void playFromPicker(viewedPlaylist, id)} />
        </div>
      </> : browsingLibrary && <>
        <div className="playlist-covers">
          <button type="button" aria-current={choice === 'local' || (!choice && !study && activePlaylist === 'local') || undefined} onClick={() => choose('local')}>
            {albumCover(localLibrary?.cover) ? <img src={albumCover(localLibrary?.cover)} alt="" /> : <span className="playlist-cover-empty"><CustomerServiceOutlined /></span>}
            <strong>本地歌曲</strong><small>{localError || (localLibrary ? `${localLibrary.count} 首` : '正在读取…')}</small>
          </button>
          {lists.map(item => <button key={item.id} type="button" aria-current={choice === item.id || undefined} onClick={() => choose(item.id)}>
            {albumCover(item.cover) ? <img src={albumCover(item.cover)} alt="" loading="lazy" /> : <span className="playlist-cover-empty"><CustomerServiceOutlined /></span>}
            <strong>{item.name}</strong><small>{item.trackCount} 首</small></button>)}
        </div>
        {(libraryError || localError) && <p>{libraryError || localError} <Button type="link" onClick={() => setReload(n => n + 1)}>刷新歌单</Button></p>}
      </>}
    </Modal>
  </>;
  const modePicker = <ModePicker value={study ? focus?.playbackMode : matches ? player?.mode : draftMode}
    disabled={study ? busy || !focus || !choice : disabled}
    onChange={mode => {
      if (study && focus) {
        void execute(async () => {
          const result = await request.post('/devices/study', {sessionId: focus.id, action: 'playback_mode',
            playlistId: choice, playbackMode: mode});
          setFocus(result.data);
        });
      } else {
        setDraftMode(mode);
        if (matches) void command('mode', { mode });
      }
    }} />;
  const transport = <PlaybackSparks><div className="album-controls">
    <Button data-playback-control type="text" aria-label="上一首" icon={<StepBackwardFilled />} disabled={disabled || !matches} onClick={() => command('previous')} />
    <Button data-playback-control type="primary" shape="circle" size={study ? "middle" : "large"} aria-label={playing ? '暂停' : '播放'} icon={playing ? <PauseOutlined /> : <CaretRightFilled />}
      disabled={disabled || (study && !choice)} onClick={() => command(playing ? 'pause' : matches ? 'resume' : 'play')} />
    <Button data-playback-control type="text" aria-label="下一首" icon={<StepForwardFilled />} disabled={disabled || !matches} onClick={() => command('next')} />
    {modePicker}
    <div className="overview-volume">
      <span>音量 {volumeDraft ?? sourceVolume}%</span>
      <Slider ariaLabelForHandle="音乐音量" min={0} max={100} disabled={disabled || (study && !choice)}
        value={volumeDraft ?? sourceVolume} onChange={setVolumeDraft}
        onChangeComplete={async value => { await command('volume', { volume: value }); setVolumeDraft(null); }} />
    </div>
  </div></PlaybackSparks>;
  const studyProgress = <>
        <progress aria-label="播放进度" max={duration || 1} value={Math.min(position, duration)} />
        <div className="album-time"><span>{playbackClock(position)}</span><span>{playbackClock(duration)}</span></div>
  </>;
  const title = matches ? player?.title || player?.name : choice === 'local' ? '本地歌曲' : list?.name;
  const displayTitle = matches && player?.trackId && title
    ? <BlurText key={`${player.trackId}:${title}`} text={title} /> : title;
  const artist = matches ? player?.artist || player?.playlistName : '';
  const warning = error || player?.error;
  if (study) return <section className="overview-music-card">
    <header><h2>{expanded ? '默认纯音乐歌单' : '专注纯音乐'}</h2>{!expanded && <Link to="/music" className="music-space-link">打开音乐空间 ›</Link>}</header>
    <div className="overview-music-body">
      {onGrowth ? <button type="button" className="pet-growth-trigger" aria-label="查看宠物成长" aria-haspopup="dialog" onClick={onGrowth}>
        <PetArtwork player={matches ? player : undefined} tilted />
      </button> : <div className="pet-growth-trigger"><PetArtwork player={matches ? player : undefined} tilted /></div>}
      <div className="album-details"><h3>{displayTitle || (choice ? '已绑定歌单' : '尚未绑定歌单')}</h3>
        {choice && <div className="bound-study-playlist">
          {albumCover(choice === 'local' ? localLibrary?.cover : list?.cover) && <img alt="" src={albumCover(choice === 'local' ? localLibrary?.cover : list?.cover)} />}
          <span>已绑定 · {choice === 'local' ? '本地歌曲' : list?.name || choice}</span>
        </div>}
        {artist && <p>{artist}</p>}
        <div className="study-playlist-actions">{playlistPicker}</div>{studyProgress}{transport}
        {(warning || !device) && <small role="status">{warning || '等待设备连接'}</small>}
      </div>
    </div>
    {expanded && choice && <PlaylistTracks key={choice} playlist={choice} disabled={disabled}
      state={matches ? player : undefined} play={id => void command('play', { trackId: id })} />}
  </section>;
  return <div className="conversation-hero overview-listening">
    <CompanionCard decorativeMotion={false}>
      <div className="conversation-copy album-details">
        <div className="overview-listening-info">
          <h2>和{name}一起听歌</h2>
          {displayTitle && <div className="overview-track">
            <h3 className="overview-track-title">{displayTitle}</h3>
            {artist && <p className="overview-track-artist">{artist}</p>}
          </div>}
        </div>
        <div className="overview-listening-controls">
          {matches && player && <PlaybackTimeline state={player} deviceId={device?.id || ''}
            source={player.source ?? source} seconds={position} disabled={disabled}
            onSeek={(trackId, position) => command('seek', { trackId, position })} />}
          {transport}
          <div className="conversation-actions overview-music-actions">{playlistPicker}<Link to="/music">打开音乐空间 ›</Link></div>
        </div>
      </div>
      <button type="button" className="conversation-pet" aria-label="查看宠物成长" aria-haspopup="dialog" onClick={onGrowth}>
        <PetArtwork player={player} tilted /><span className="overview-growth-label">查看成长 ›</span>
      </button>
      <div className="conversation-status" role="status">{warning || (device ? ['设备已连接', labels[player?.state || 'stopped']].filter(Boolean).join(' · ') : '等待设备连接')}</div>
    </CompanionCard>
    {player?.trackId && <LyricsPanel source={player.source || 'local'} trackId={player.trackId} seconds={seconds} />}
  </div>;
}
