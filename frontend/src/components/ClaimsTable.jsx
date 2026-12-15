import { useState } from 'react';
import ClaimDetail from './ClaimDetail.jsx';

/** Pick the status word and colour for one claim. */
function status(claim) {
  if (claim.is_denied) return 'denied';
  if (claim.flags.includes('underpaid')) return 'underpaid';
  return 'paid';
}

/** The claims on one payment. Click a row to expand its explanation. */
export default function ClaimsTable({ claims, explanations }) {
  const [openId, setOpenId] = useState(null);

  return (
    <table>
      <thead>
        <tr>
          <th>Claim</th>
          <th>Patient</th>
          <th className="num">Billed</th>
          <th className="num">Paid</th>
          <th className="num">Unpaid</th>
          <th>Next step</th>
        </tr>
      </thead>
      <tbody>
        {claims.map((claim) => {
          const state = status(claim);
          const open = openId === claim.claim_id;
          return [
            <tr
              className="claim"
              key={claim.claim_id}
              onClick={() => setOpenId(open ? null : claim.claim_id)}
            >
              <td>
                <span className={`dot ${state}`} />
                {claim.claim_id}
              </td>
              <td className="muted">{claim.patient_name || '—'}</td>
              <td className="num">{claim.charged}</td>
              <td className="num">{claim.paid}</td>
              <td className="num">{claim.unpaid}</td>
              <td>
                {claim.next_step || state}
                {claim.next_steps?.length > 1 && (
                  <span className="more"> +{claim.next_steps.length - 1} more</span>
                )}
              </td>
            </tr>,
            open && (
              <ClaimDetail
                key={`${claim.claim_id}-detail`}
                claim={claim}
                explanation={explanations[claim.claim_id]}
              />
            ),
          ];
        })}
      </tbody>
    </table>
  );
}
