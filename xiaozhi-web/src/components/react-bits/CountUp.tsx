import { useLayoutEffect, useRef } from 'react';

// React Bits Count Up, adapted for scores that can change while a panel is open.
export default function CountUp({ value, active }: { value: number; active: boolean }) {
  const label = useRef<HTMLSpanElement>(null);
  const displayed = useRef(value);
  const wasActive = useRef(false);

  useLayoutEffect(() => {
    const node = label.current;
    if (!node) return;

    const from = wasActive.current ? displayed.current : 0;
    wasActive.current = active;
    const update = (next: number) => {
      displayed.current = next;
      const text = String(Math.round(next));
      if (node.textContent !== text) node.textContent = text;
    };
    if (!active || from === value) {
      update(value);
      return;
    }

    update(from);
    const start = performance.now();
    let frame = requestAnimationFrame(function animate(now) {
      const fraction = Math.min(1, (now - start) / 520);
      update(from + (value - from) * (1 - (1 - fraction) ** 3));
      if (fraction < 1) frame = requestAnimationFrame(animate);
    });
    return () => cancelAnimationFrame(frame);
  }, [active, value]);

  return <span ref={label} aria-hidden="true">{value}</span>;
}
