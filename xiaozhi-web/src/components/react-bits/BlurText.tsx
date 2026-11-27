import { useMemo } from 'react';
import type { CSSProperties } from 'react';
import './BlurText.css';

// React Bits Blur Text, adapted for a short, once-per-track title reveal.
const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'word' }) : null;

export default function BlurText({ text }: { text: string }) {
  const pieces = useMemo(() => segmenter
    ? Array.from(segmenter.segment(text), ({ segment }) => segment)
    : text.split(/(\s+)/), [text]);

  return <span className="react-bits-blur-text">
    <span className="react-bits-blur-text-label">{text}</span>
    <span aria-hidden="true">{pieces.map((piece, index) => /^\s+$/.test(piece) ? piece :
      <span className="react-bits-blur-text-piece" key={index}
        style={{ '--blur-delay': `${Math.min(index * 22, 110)}ms` } as CSSProperties}>{piece}</span>
    )}</span>
  </span>;
}
