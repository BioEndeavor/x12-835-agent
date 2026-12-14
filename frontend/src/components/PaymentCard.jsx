import ClaimsTable from './ClaimsTable.jsx';

/** Format an 835 date (CCYYMMDD) for reading. */
function readableDate(raw) {
  if (!raw || raw.length !== 8) return null;
  return `${raw.slice(6, 8)}/${raw.slice(4, 6)}/${raw.slice(0, 4)}`;
}

/** One payment: the cheque, who sent it, and the claims it covers. */
export default function PaymentCard({ payment, explanations }) {
  const paid = readableDate(payment.payment_date);
  return (
    <div className="card">
      <div className="payment-head">
        <div>
          <div className="trace">Trace {payment.trace_number}</div>
          <div className="meta">
            {payment.payer || 'unknown payer'} → {payment.payee || 'unknown payee'}
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div className="amount">${payment.amount}</div>
          <div className="meta">
            {payment.payment_method || 'method not stated'}
            {paid ? ` · paid ${paid}` : ' · no payment date'}
          </div>
        </div>
      </div>

      <div className="row" style={{ marginTop: 10 }}>
        <span className="pill">
          {payment.claim_count} claim{payment.claim_count === 1 ? '' : 's'}
        </span>
        <span className={`pill ${payment.reconciled ? 'ok' : 'bad'}`}>
          {payment.reconciled ? 'reconciled' : `off by $${payment.reconcile_difference}`}
        </span>
        {payment.provider_adjustments.map((pa, i) => (
          <span className="pill" key={i}>
            PLB {pa.reason} ${pa.amount}
          </span>
        ))}
      </div>

      <ClaimsTable claims={payment.claims} explanations={explanations} />
    </div>
  );
}
