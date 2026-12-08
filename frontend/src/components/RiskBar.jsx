export default function RiskBar({ value }) {
  const pct = Math.round((value || 0) * 100);
  return (
    <div className="riskbar" title={`${pct}%`}>
      <div className="track">
        <div className="fill" style={{ width: `${Math.min(pct, 100)}%` }} />
      </div>
      <span>{pct}%</span>
    </div>
  );
}
