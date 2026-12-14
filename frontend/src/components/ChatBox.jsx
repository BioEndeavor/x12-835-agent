import { useState } from 'react';

const SUGGESTIONS = [
  'Why was LAB1003 denied?',
  'Where did the $290 on SPLIT1005 go?',
  'Who paid, and when?',
];

/** Ask free questions about the loaded file. Answers come from tools only. */
export default function ChatBox({ turns, busy, enabled, onAsk }) {
  const [text, setText] = useState('');

  function submit(event) {
    event.preventDefault();
    const question = text.trim();
    if (!question) return;
    setText('');
    onAsk(question);
  }

  return (
    <div className="card chat">
      <h2>Ask about this file</h2>

      <div className="chat-log">
        {turns.length === 0 && (
          <p className="muted" style={{ fontSize: 14, marginTop: 0 }}>
            {enabled
              ? 'Every figure in an answer comes from a tool reading the file. If the file does not contain it, the agent says so.'
              : 'Load a file first.'}
          </p>
        )}
        {turns.map((turn, i) => (
          <div className={`bubble ${turn.who}`} key={i}>
            {turn.text}
          </div>
        ))}
        {busy && <div className="bubble agent muted">looking…</div>}
      </div>

      {enabled && turns.length === 0 && (
        <div className="suggestions">
          {SUGGESTIONS.map((question) => (
            <button key={question} disabled={busy} onClick={() => onAsk(question)}>
              {question}
            </button>
          ))}
        </div>
      )}

      <form onSubmit={submit}>
        <input
          type="text"
          placeholder="Why was LAB1003 denied?"
          value={text}
          disabled={!enabled || busy}
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" disabled={!enabled || busy || !text.trim()}>
          Ask
        </button>
      </form>
    </div>
  );
}
