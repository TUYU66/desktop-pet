import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Avatar, Button, Empty, Input, Spin } from 'antd';
import { CustomerServiceOutlined, PlayCircleOutlined } from '@ant-design/icons';
import { neteaseApi, type OnlineTrack } from '../../api/netease';
import request from '../../api/request';
import { albumCover } from './lyrics';
import { labels, type PlayerState } from './PlayerControls';

type RowProps = {
  state?: PlayerState;
  disabled: boolean;
  play: (id: string) => void;
  extra?: (track: OnlineTrack) => ReactNode;
};

export function TrackRows({ items, state, disabled, play, extra }: RowProps & { items: OnlineTrack[] }) {
  return <div className="music-tracks">{items.map((track, index) => {
    const selected = state?.trackId === track.id;
    const title = track.title || track.name;
    return <div className={`music-track ${selected ? 'selected' : ''}`} key={track.id}>
      <span className="music-number">{String(index + 1).padStart(2, '0')}</span>
      <Avatar className="music-row-cover" shape="square" size={48} src={albumCover(track.cover)} icon={<CustomerServiceOutlined />} />
      <div className="music-track-title"><strong>{title}</strong><small>{track.artist || '未知歌手'} · {track.album || '未知专辑'}
        {track.durationMs > 0 && ` · ${Math.floor(track.durationMs / 60000)}:${String(Math.floor(track.durationMs / 1000) % 60).padStart(2, '0')}`}
        {selected && ` · ${labels[state.state] || state.state}`}</small></div>
      <Button aria-label={`播放 ${title}`} icon={<PlayCircleOutlined />} disabled={disabled} onClick={() => play(track.id)}>播放</Button>
      {extra?.(track)}
    </div>;
  })}</div>;
}

export default function PlaylistTracks({ playlist, ...rowProps }: RowProps & { playlist: string }) {
  const [filter, setFilter] = useState('');
  const [items, setItems] = useState<OnlineTrack[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const retry = useRef<() => void>(() => {});
  const local = useRef<OnlineTrack[] | null>(null);
  const query = filter.trim();

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const found = new Map<string, OnlineTrack>();
    let offset = 0;
    let busy = false;
    let done = false;
    let observer: IntersectionObserver | undefined;
    setItems([]); setError(''); setLoading(true);
    async function load() {
      if (busy || done || signal.aborted) return;
      busy = true;
      observer?.disconnect();
      setLoading(true); setError('');
      try {
        do {
          if (playlist === 'local') {
            const tracks: OnlineTrack[] = local.current ?? (await request.get('/music', { signal })).data.tracks;
            if (signal.aborted) return;
            local.current = tracks;
            const terms = query.toLocaleLowerCase().split(/\s+/);
            const matches = tracks.filter(track => {
              const text = [track.title, track.name, track.artist, track.album].join(' ').toLocaleLowerCase();
              return terms.every(term => text.includes(term));
            });
            setItems(matches);
            done = true;
          } else {
            const page = await neteaseApi.songs(playlist, offset, query, signal);
            if (signal.aborted) return;
            if (page.hasMore && page.nextOffset <= offset) throw new Error('歌单分页异常');
            for (const track of page.items) found.set(track.id, track);
            setItems([...found.values()]);
            offset = page.nextOffset;
            done = !page.hasMore;
          }
        } while (query && !done);
        if (!done && end.current) observer?.observe(end.current);
      } catch {
        if (!signal.aborted) setError('歌单曲目暂时无法读取');
      } finally {
        busy = false;
        if (!signal.aborted) setLoading(false);
      }
    }
    observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) void load();
    }, { rootMargin: '0px 0px 180px' });
    retry.current = load;
    const timer = window.setTimeout(load, query ? 300 : 0);
    return () => { window.clearTimeout(timer); controller.abort(); observer.disconnect(); };
  }, [playlist, query]);

  return <section aria-label="歌单曲目">
    <Input.Search className="netease-playlist-filter" aria-label="检索当前歌单" maxLength={100} allowClear
      placeholder="在整个歌单中搜索歌名、歌手或专辑" value={filter} onChange={event => setFilter(event.target.value)} />
    <TrackRows {...rowProps} items={items} />
    {error ? <p role="status">{error} <Button onClick={() => retry.current()}>重试</Button></p>
      : loading ? <Spin aria-label="正在加载歌曲" />
      : !items.length && <Empty description={query ? '整个歌单中没有匹配歌曲' : '歌单中没有可查看的歌曲'} />}
    <div ref={end} aria-hidden="true" style={{ height: 1 }} />
  </section>;
}
