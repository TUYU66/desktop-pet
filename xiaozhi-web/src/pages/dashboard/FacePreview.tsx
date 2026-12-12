type Pose = readonly [number, number, number, number, number, number, number, number, number?, number?, number?];
type Face = { pose: Pose; effect?: string; gaze?: number };

// Match the animated pose targets in RoboEyes::FindExpression.
const faces: Record<string, Face> = {
  neutral: { pose: [1,1,.45,0,.018,0,.10,1] },
  happy: { pose: [.32,.32,.45,.82,.07,.08,.16,1.05,.82], effect: 'stars' },
  laughing: { pose: [.20,.20,.45,.94,.05,.67,.19,1.05,.94], effect: 'stars' },
  loving: { pose: [.40,.40,.45,.74,.06,.10,.13,1,.74], effect: 'hearts' },
  curious: { pose: [1.05,.73,.45,0,.02,.22,.08,.93,0,-.23], effect: 'question' },
  confused: { pose: [.85,.48,.45,0,-.03,.12,.09,.91,-.1,.48], effect: 'question' },
  surprised: { pose: [1.17,1.17,.50,0,0,.84,.075,.85], effect: 'rays' },
  shy: { pose: [.60,.55,.45,.40,.035,0,.08,.89,.25,-.16,.035], effect: 'blush' },
  confident: { pose: [.65,.55,.43,.38,.048,.05,.14,1,.20,-.25], effect: 'rays' },
  winking: { pose: [.15,.95,.45,.88,.055,.08,.14,1], effect: 'stars' },
  peek_left: { pose: [1,1,.45,0,.018,0,.10,1], gaze: -1 },
  peek_right: { pose: [1,1,.45,0,.018,0,.10,1], gaze: 1 },
  daydream: { pose: [.65,.65,.45,0,0,0,.065,.91], effect: 'daydream', gaze: 2 },
  snoring: { pose: [.14,.14,.48,-.34,.01,.40,.065,1,-.34,0,.07], effect: 'sleep' },
  yawn: { pose: [.13,.13,.45,.50,0,1,.095,1,.50,0,.04] },
  sad: { pose: [.72,.72,.44,-.10,-.03,.06,.095,.91,-.10,-.67] },
  crying: { pose: [.24,.24,.45,-.35,-.05,.42,.12,1,-.35,.44], effect: 'tears' },
  angry: { pose: [.57,.57,.34,-.17,-.042,.05,.11,1,-.17,.82], effect: 'angry' },
  chuckle: { pose: [.45,.45,.45,.65,.045,.22,.14,1,.65] },
  listening: { pose: [1.05,1.05,.45,0,.02,.05,.085,.98] },
  thinking: { pose: [.80,.92,.45,0,0,.06,.07,.92,.08], effect: 'question' },
  singing: { pose: [.29,.29,.48,.8,.04,.5,.15,1.05,.8], effect: 'music' },
  reminder_call: { pose: [1.02,1.02,.45,0,.033,.21,.14,.97], effect: 'rays' },
  reminder_wait: { pose: [.97,.97,.45,0,.016,.05,.075,1], effect: 'daydream' },
  reminder_ack: { pose: [.30,.30,.45,.84,.06,.24,.16,1.05,.84], effect: 'confetti' },
};
const aliases: Record<string, string> = {
  relaxed: 'neutral', speaking: 'neutral', funny: 'laughing', silly: 'laughing',
  embarrassed: 'shy', shocked: 'surprised', closed: 'snoring', sleepy: 'snoring', tired: 'snoring', cool: 'confident',
  delicious: 'loving', kissy: 'loving',
};
const width = 240;
const height = 160;
const eyeWidth = Math.floor(width * .26);
const eyeHeight = Math.min(height * .40, Math.floor(width * .23));
const eyeGap = Math.floor(width * .12);
const eyeRadius = Math.floor(eyeWidth / 3);
const eyeY = height * .40;
const mouthY = height * .76;
const stroke = Math.max(2, width / 95);

function mouthContour(pose: Pose, gazeX: number) {
  const points: string[] = [];
  for (const side of [-1, 1]) {
    for (let step = 0; step <= 32; step++) {
      const t = side === -1 ? step / 16 - 1 : 1 - step / 16;
      const x = width / 2 + gazeX * .18 + t * width * pose[6] / 2;
      const y = mouthY + height * ((pose[10] ?? 0) * .30 + pose[4] * (1 - t * t))
        + side * (height * .068 * pose[5] * Math.sqrt(Math.max(0, 1 - t * t)) + stroke / 2);
      points.push(`${points.length ? 'L' : 'M'}${x.toFixed(2)},${y.toFixed(2)}`);
    }
  }
  return points.join(' ') + ' Z';
}

function FaceEffect({ effect, color }: { effect?: string; color: string }) {
  switch (effect) {
    case 'hearts': return <g fill="#ff6c9c">{[[-94,-12],[94,-24],[86,18]].map(([x,y], i)=><path key={i} transform={`translate(${120+x} ${eyeY+y}) scale(.55)`} d="M0 4 C-16 -7 -18 -17 -9 -19 C-4 -20 0 -17 0 -13 C0 -17 4 -20 9 -19 C18 -17 16 -7 0 4Z"/>)}</g>;
    case 'stars': return <g stroke="#ffdd66" strokeWidth="1.6" strokeLinecap="round">{[[-100,-30],[-100,30],[100,-30],[100,30]].map(([x,y], i)=><path key={i} d={`M${120+x-4} ${eyeY+y}h8 M${120+x} ${eyeY+y-4}v8`}/>)}</g>;
    case 'question': return <g stroke="#ffd782" strokeWidth="2" fill="none" strokeLinecap="round"><path d="M198 24 C198 16 210 16 210 23 C210 29 204 28 204 34"/><circle cx="204" cy="40" r="1" fill="#ffd782"/></g>;
    case 'rays': return <g stroke="#ffdf84" strokeWidth="1.6" strokeLinecap="round">{[-1,1].flatMap(side=>[-1,0,1].map(i=><path key={`${side}:${i}`} d={`M${120+side*94} ${eyeY+i*10}l${side*6} ${i*3}`}/>))}</g>;
    case 'daydream': return <g fill="#b9bdff" opacity=".7">{[145,151,157].map(x=><circle key={x} cx={x} cy="24" r="1.3"/>)}</g>;
    case 'sleep': return <g className="lcd-face-snore" stroke={color} strokeWidth="1.5" strokeLinecap="round" fill="none"><path d="M180 53h6l-6 6h6 M194 41h8l-8 8h8 M208 28h10l-10 10h10"/></g>;
    case 'blush': return <g stroke="#ff819a" strokeWidth="1.8" strokeLinecap="round">{[-1,1].flatMap(side=>[-1,0,1].map(i=><path key={`${side}:${i}`} d={`M${120+side*87+i*5} 98l2 5`}/>))}</g>;
    case 'tears': return <g fill="#82cfff">{[52,188].map(x=><path key={x} d={`M${x} 96q-6 8 0 9q6-1 0-9Z`}/>)}</g>;
    case 'angry': return <path d="M170 8v12 M176 8v12 M167 11h12 M167 17h12" stroke="#ff6060" strokeWidth="2"/>;
    case 'music': return <g fill={color}><path d="M201 29v18a4 3 0 1 1-2-3V28l13-3v17a4 3 0 1 1-2-3V28Z"/></g>;
    case 'confetti': return <g>{[[-75,19],[-94,38],[82,22],[99,39],[-28,10],[32,11]].map(([x,y],i)=><rect key={i} x={120+x} y={y} width="3" height="4" fill={['#ff8eab','#ffdb66','#76e8cc','#9ba7ff'][i%4]}/>)}</g>;
    default: return null;
  }
}

function drawEye(pose: Pose, side: 0 | 1, cx: number, cy: number, color: string, glance: number) {
  const span = eyeWidth * pose[7] / 2;
  const halfHeight = Math.max(1, eyeHeight * pose[side] / 2);
  const radius = Math.min(span, halfHeight, Math.max(1, eyeRadius * (pose[2] / .45) * pose[7] * (2 * halfHeight / eyeHeight)));
  const arch = (side ? pose[8] : pose[3]) ?? 0;
  const tilt = (pose[9] ?? 0) * (side ? -1 : 1);
  if (!arch && !tilt) {
    return <g key={side}>
      <rect x={cx - span} y={cy - halfHeight} width={2 * span} height={2 * halfHeight} rx={radius} fill={color}/>
      {glance !== 0 && <ellipse cx={cx + glance * span * .42} cy={cy} rx={5.2} ry={7.2} fill="#000" opacity={210 / 255}/>}
    </g>;
  }
  const bendSpan = Math.min(span, width * .09);
  const points: string[] = [];
  for (const sign of [-1, 1]) {
    for (let step = 0; step <= 28; step++) {
      const t = sign * (1 - step / 14);
      const offset = t * span;
      const edge = Math.min(1, Math.max(0, (Math.abs(offset) - span + radius) / radius));
      const center = cy - arch * bendSpan * .68 * (1 - t * t) + tilt * t * bendSpan * .35;
      const x = cx + offset;
      const y = center + sign * Math.max(1, halfHeight - radius + radius * Math.sqrt(1 - edge * edge));
      points.push(`${x.toFixed(2)},${y.toFixed(2)}`);
    }
  }
  return <polygon key={side} points={points.join(' ')} fill={color}/>;
}

type Props = { expression: string | null; label: string; eyeColor: string; mouthColor: string; speaking: boolean; animate: boolean };

export default function FacePreview({ expression, label, eyeColor, mouthColor, speaking, animate }: Props) {
  const name = expression ? aliases[expression] ?? expression : '';
  const face = faces[name];
  if (!face) return <div className="lcd-face-screen lcd-face-empty">{expression ? '当前表情暂不支持预览' : '等待设备上报表情'}</div>;
  const { pose, effect, gaze = 0 } = face;
  const gazeX = gaze === 2 ? width * .045 : 0;
  const glance = gaze === 2 ? 0 : gaze;
  const cy = eyeY + height * ((pose[10] ?? 0) - (gaze === 2 ? .07 : 0));
  const talking = speaking || name === 'singing';
  const blink = !['winking', 'yawn', 'snoring'].includes(name);
  return <div className={`lcd-face-screen${animate ? ' lcd-face-animated' : ''}`}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${label}，眼睛和嘴巴的 LCD 预览`}>
      <g className={blink ? 'lcd-face-eyes' : undefined}>
        {([0, 1] as const).map(side => {
          const cx = width / 2 + gazeX + (side ? 1 : -1) * (eyeWidth + eyeGap) / 2;
          return drawEye(pose, side, cx, cy, eyeColor, glance);
        })}
      </g>
      {talking
        ? <rect className="lcd-face-speaking-mouth" x={width / 2 + gazeX * .18 - width * pose[6] * .35} y={mouthY - 6} width={width * pose[6] * .7} height="12" rx="6" fill={mouthColor}/>
        : <path className={name === 'snoring' ? 'lcd-face-snore-mouth' : undefined} d={mouthContour(pose, gazeX)} fill={mouthColor}/>}
      <FaceEffect effect={effect} color={eyeColor}/>
    </svg>
  </div>;
}
