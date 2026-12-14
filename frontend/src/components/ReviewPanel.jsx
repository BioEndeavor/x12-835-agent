import { useState } from 'react';

/**
 * Shown only while a run is paused. Approving lets the graph finish;
 * rejecting ends it with no explanations.
 */
export default function ReviewPanel({ review, busy, onDecide }) {
  const [note, setNote] = useState('');

  return (
    <div className="card review">
      <h2>Awaiting human review</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        {review.reason ||
          'These claims are denied or above the review threshold. Nothing is explained or actioned until you decide.'}
      </p>

      {review.claims.map((claim) => (
        <div className="review-claim" key={claim.claim_id}>
          <div className="row">
            <strong>{claim.claim_id}</strong>
            <span className="muted">{claim.patient}</span>
            <span className="num">${claim.unpaid} unpaid</span>
          </div>
          <div className="codes">
            {claim.flags.map((flag) => (
              <span className="code" key={flag}>
                {flag}
              </span>
            ))}
            {claim.codes.map((code) => (
              <span className="code" key={code}>
                {code}
              </span>
            ))}
          </div>
          <div className="meta">suggested: {claim.suggested_next_step}</div>
        </div>
      ))}

      <div className="row" style={{ marginTop: 14 }}>
        <input
          type="text"
          placeholder="note (optional)"
          value={note}
          disabled={busy}
          onChange={(e) => setNote(e.target.value)}
          style={{ flex: 1, minWidth: 160 }}
        />
        <button disabled={busy} onClick={() => onDecide(true, note)}>
          Approve
        </button>
        <button disabled={busy} onClick={() => onDecide(false, note)}>
          Reject
        </button>
      </div>
    </div>
  );
}
