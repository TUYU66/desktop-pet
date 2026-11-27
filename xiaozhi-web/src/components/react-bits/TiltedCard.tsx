import type { PointerEvent, ReactNode } from 'react';
import './TiltedCard.css';

// React Bits Tilted Card, adapted for existing artwork instead of a standalone image.
const tiltDegrees = 9;
const tiltMedia = typeof window === 'undefined' ? null
  : window.matchMedia('(hover: hover) and (pointer: fine)');

function tilt(event: PointerEvent<HTMLSpanElement>) {
  if (event.pointerType !== 'mouse' || !tiltMedia?.matches) return;
  const { currentTarget: card, clientX, clientY } = event;
  const bounds = card.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return;
  const x = Math.min(1, Math.max(0, (clientX - bounds.left) / bounds.width));
  const y = Math.min(1, Math.max(0, (clientY - bounds.top) / bounds.height));
  card.style.setProperty('--tilt-x', `${(0.5 - y) * 2 * tiltDegrees}deg`);
  card.style.setProperty('--tilt-y', `${(x - 0.5) * 2 * tiltDegrees}deg`);
  card.style.setProperty('--tilt-light-x', `${x * 100}%`);
  card.style.setProperty('--tilt-light-y', `${y * 100}%`);
  card.dataset.tilted = '';
}

function resetTilt(event: PointerEvent<HTMLSpanElement>) {
  delete event.currentTarget.dataset.tilted;
}

export default function TiltedCard({ children }: { children: ReactNode }) {
  return <span className="react-bits-tilted-card" onPointerMove={tilt} onPointerLeave={resetTilt} onPointerCancel={resetTilt}>
    <span className="react-bits-tilted-card-body">{children}</span>
  </span>;
}
