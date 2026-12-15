/** The expanded row under a claim: why, and what to do about it. */
export default function ClaimDetail({ claim, explanation }) {
  const steps = claim.next_steps ?? [];
  return (
    <tr className="detail">
      <td colSpan={6}>
        <div>
          {explanation ||
            (claim.flags.length === 0
              ? 'Paid in full. Nothing to do.'
              : 'No explanation yet — approve the review to generate one.')}
        </div>

        {steps.length > 0 && (
          <div className="steps">
            {steps.map((step) => (
              <div className="step" key={step.action}>
                <span className="step-action">{step.action}</span>
                <span className="step-amount">${step.amount}</span>
                <span className="step-codes">{step.codes.join(', ')}</span>
              </div>
            ))}
          </div>
        )}

        {claim.patient_responsibility !== '0.00' && (
          <div style={{ marginTop: 6 }}>
            Patient owes <strong>${claim.patient_responsibility}</strong> (CLP05).
          </div>
        )}

        <div className="codes">
          {claim.adjustments.map((adj, i) => (
            <span className="code" key={i}>
              {adj.code} ${adj.amount} ({adj.level})
            </span>
          ))}
          {claim.remark_codes.map((code) => (
            <span className="code" key={code}>
              RARC {code}
            </span>
          ))}
        </div>
      </td>
    </tr>
  );
}
