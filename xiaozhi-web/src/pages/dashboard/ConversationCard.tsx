import { useModeTheme } from '../../store/modeTheme';
import { Link } from 'react-router-dom';
import CompanionCard from '../../components/motion/CompanionCard';
import TiltedCard from '../../components/react-bits/TiltedCard';
import './conversation-card.css';


export default function ConversationCard({ chat, name, online, onGrowth, onChooseTopic }: {
  chat: boolean; name: string; online: boolean | null; onGrowth: () => void; onChooseTopic: () => void;
}) {
  const topic = useModeTheme(state => state.topic?.title);
  return <div className="conversation-hero"><CompanionCard>
    <div className="conversation-copy">
      <h2>{chat ? `和${name}聊聊天` : `和${name}的一天`}</h2>
      {chat ? <p className="conversation-topic">{topic || '选一个主题，让我先开口吧。'}</p> :
        <p>用唤醒词叫我，或在这里开始对话。</p>}
      <div className="conversation-actions">
        {chat ? <button type="button" className="primary-link" onClick={onChooseTopic}>{topic ? '换个话题' : '选择聊天主题'}</button> : <Link className="primary-link" to="/chat">开始对话</Link>}
        {chat ? <Link to="/chat">打开聊天室 ›</Link> : <Link to="/memory">看看我们的记忆 ›</Link>}
      </div>
    </div>
    <button type="button" className="conversation-pet" onClick={onGrowth} aria-haspopup="dialog">
      <TiltedCard>
        <img src={import.meta.env.BASE_URL + (chat ? 'chat-companion.webp' : 'standard-companion.webp')} width="512" height="480" alt="" />
      </TiltedCard>
      <span>查看成长 ›</span>
    </button>
    <div className="conversation-status">{online === null ? '连接状态待确认' : online ? '设备已连接' : '设备未连接'}</div>
  </CompanionCard></div>;
}
