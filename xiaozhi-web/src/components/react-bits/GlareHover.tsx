import { useEffect, useRef } from 'react';
import './GlareHover.css';

// React Bits Glare Hover, adapted as a layer over the album artwork.
export default function GlareHover() {
  const bandRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const band = bandRef.current;
    const surface = band?.parentElement?.parentElement;
    if (!band || !surface) return;
    const hoverMedia = window.matchMedia('(hover: hover) and (pointer: fine)');
    let sweep: Animation | undefined;

    const start = (event: PointerEvent) => {
      if (event.pointerType !== 'mouse' || !hoverMedia.matches) return;
      const { left, width } = surface.getBoundingClientRect();
      sweep?.cancel();
      sweep = band.animate([
        { transform: 'translateX(-100%)', opacity: 1 },
        { transform: 'translateX(100%)', opacity: 1 },
      ], {
        duration: 720,
        easing: 'cubic-bezier(.35, .05, .65, .95)',
        direction: event.clientX < left + width / 2 ? 'normal' : 'reverse',
      });
    };
    const stop = () => sweep?.cancel();
    surface.addEventListener('pointerenter', start);
    hoverMedia.addEventListener('change', stop);
    return () => {
      stop();
      surface.removeEventListener('pointerenter', start);
      hoverMedia.removeEventListener('change', stop);
    };
  }, []);

  return <span className="react-bits-glare-hover" aria-hidden="true">
    <span className="react-bits-glare-hover-band" ref={bandRef} />
  </span>;
}
