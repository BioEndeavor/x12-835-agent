import { useEffect, useState } from 'react';
import * as api from './api.js';
import Banner from './components/Banner.jsx';
import ChatBox from './components/ChatBox.jsx';
import FileControls from './components/FileControls.jsx';
import PaymentCard from './components/PaymentCard.jsx';
import ReviewPanel from './components/ReviewPanel.jsx';

/**
 * The whole screen. Holds the one run and the chat, and passes both down;
 * every network call goes through api.js.
 */
export default function App() {
  const [samples, setSamples] = useState([]);
  const [agent, setAgent] = useState('graph');
  const [model, setModel] = useState('anthropic:claude-haiku-5-5');
  const [run, setRun] = useState(null);
  const [turns, setTurns] = useState([]);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    api
      .health()
      .then((info) => setSamples(info.samples))
      .catch((err) => setError(err.message));
  }, []);

  /** Run one request, showing its error rather than throwing it away. */
  async function attempt(work, setFlag = setBusy) {
    setFlag(true);
    setError(null);
    try {
      return await work();
    } catch (err) {
      setError(err.message);
      return null;
    } finally {
      setFlag(false);
    }
  }

  async function startRun(work) {
    const result = await attempt(work);
    if (result) {
      setRun(result);
      setTurns([]);
    }
  }

  async function decide(approved, note) {
    const result = await attempt(() =>
      api.review(run.thread_id, run.session_id, approved, note),
    );
    if (result) {
      // Keep the session and thread: the response carries only the outcome.
      setRun({ ...run, ...result });
    }
  }

  async function askQuestion(question) {
    setTurns((prev) => [...prev, { who: 'you', text: question }]);
    const result = await attempt(
      () => api.ask(run.session_id, question, agent, model),
      setAsking,
    );
    setTurns((prev) => [
      ...prev,
      {
        who: 'agent',
        text: result ? result.answer : 'That question could not be answered.',
      },
    ]);
  }

  const payments = run?.file?.payments ?? [];
  const explanations = run?.explanations ?? {};

  return (
    <>
      <Banner />
      <div className="shell">
        <main>
          <FileControls
            samples={samples}
            busy={busy}
            agent={agent}
            model={model}
            onAgentChange={setAgent}
            onModelChange={setModel}
            onUpload={(file) => startRun(() => api.analyzeFile(file, agent, model))}
            onSample={(name) => startRun(() => api.analyzeSample(name, agent, model))}
          />

          {error && (
            <div className="card">
              <strong className="error">{error}</strong>
            </div>
          )}

          {run?.status === 'awaiting_review' && (
            <ReviewPanel review={run.review} busy={busy} onDecide={decide} />
          )}

          {run?.status === 'rejected' && (
            <div className="card">
              <h2>Review rejected</h2>
              <p className="muted" style={{ margin: 0 }}>
                {run.review_note || 'Nothing was explained or actioned.'}
              </p>
            </div>
          )}

          {payments.map((payment) => (
            <PaymentCard
              key={payment.trace_number}
              payment={payment}
              explanations={explanations}
            />
          ))}

          {!run && !busy && (
            <div className="card muted">Upload a file or pick a sample to begin.</div>
          )}
          {busy && <div className="card muted">Working…</div>}
        </main>

        <aside>
          <ChatBox
            turns={turns}
            busy={asking}
            enabled={Boolean(run?.session_id)}
            onAsk={askQuestion}
          />
        </aside>
      </div>
    </>
  );
}
