/** Upload, sample picker, and the agent and model dropdowns. */
export default function FileControls({
  samples,
  busy,
  agent,
  model,
  onAgentChange,
  onModelChange,
  onUpload,
  onSample,
}) {
  return (
    <div className="card">
      <h1>835 Remittance Agent</h1>
      <p className="muted" style={{ margin: '0 0 14px' }}>
        Upload a remittance file to see what was paid, what was denied, and what to do next.
      </p>

      <div className="row">
        <label>
          <input
            type="file"
            accept=".835,.txt,.edi"
            disabled={busy}
            onChange={(e) => e.target.files[0] && onUpload(e.target.files[0])}
          />
        </label>

        <select
          disabled={busy || samples.length === 0}
          defaultValue=""
          onChange={(e) => e.target.value && onSample(e.target.value)}
        >
          <option value="">Try a sample file…</option>
          {samples.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </div>

      <div className="row" style={{ marginTop: 12 }}>
        <label className="muted">
          agent{' '}
          <select
            value={agent}
            disabled={busy}
            onChange={(e) => onAgentChange(e.target.value)}
          >
            <option value="graph">graph (LangGraph)</option>
            <option value="custom">custom (raw loop)</option>
          </select>
        </label>
        <label className="muted">
          model{' '}
          <select
            value={model}
            disabled={busy}
            onChange={(e) => onModelChange(e.target.value)}
          >
            <option value="anthropic:claude-haiku-5-5">claude-haiku-5-5</option>
            <option value="anthropic:claude-sonnet-5-5">claude-sonnet-5-5</option>
          </select>
        </label>
      </div>
    </div>
  );
}
