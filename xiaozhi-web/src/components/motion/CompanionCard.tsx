import type { ReactNode } from 'react';
import ClickSpark from '../react-bits/ClickSpark';
import { useModeTheme } from '../../store/modeTheme';

export default function CompanionCard({ children, decorativeMotion = true, label = '桌面伙伴' }: {
  children: ReactNode; decorativeMotion?: boolean; label?: string;
}) {
  const accent = useModeTheme(state => state.mode.accent);
  return <section className="companion-card" aria-label={label}>
    <ClickSpark className="companion-welcome" sparkColor={accent} sparkCount={6}
      sparkSize={7} sparkRadius={22} sparkWidth={1.4} duration={420} randomness={.15} disabled={!decorativeMotion}>
      {children}
    </ClickSpark>
  </section>;
}
