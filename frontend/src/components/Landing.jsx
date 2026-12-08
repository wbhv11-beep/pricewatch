import Icon from "../icons.jsx";

const STEPS = [
  { icon: "mail", t: "Read only subscription emails", d: "From a fixed list of vendors. Everything else in your inbox is never opened." },
  { icon: "db", t: "Keep only prices and dates", d: "The email text is thrown away. Only the extracted facts are stored." },
  { icon: "spark", t: "Forecast and explain", d: "Risk of a price rise in 3, 6 and 12 months, with a clear reason you can check." },
];

export default function Landing({ me, onDemo, busy }) {
  return (
    <>
      <section className="hero">
        <div className="hero-text">
          <span className="chip"><Icon name="shield" size={15} /> Private by design</span>
          <h2>See which subscriptions are about to cost more.</h2>
          <p>
            PriceWatch learns from your subscription emails and public price history, then tells you which plan is likely to
            get more expensive, roughly when, and exactly why.
          </p>
          <div className="actions">
            {me.google_configured ? (
              <a className="btn primary lg" href="/api/auth/login">Connect Gmail <Icon name="arrow" /></a>
            ) : (
              <button className="btn lg" disabled title="Add Google keys in backend/.env first (see README)">Connect Gmail (not set up yet)</button>
            )}
            {me.demo_mode_available && (
              <button className="btn primary lg" onClick={onDemo} disabled={busy}>Try with demo data <Icon name="arrow" /></button>
            )}
          </div>
          <p className="small">Gmail access is read-only and can be revoked any time. The demo uses made-up sample emails, so no Google account is needed.</p>
        </div>
        <div className="hero-card" aria-hidden="true">
          <div className="hc-row"><span className="av" style={{ background: "#e11d48" }}>N</span><div><b>Netflix</b><small>Standard · ₹499 / month</small></div><span className="band High">High</span></div>
          <div className="hc-bar"><i style={{ width: "72%" }} /></div>
          <div className="hc-row"><span className="av" style={{ background: "#0ea5a4" }}>S</span><div><b>Spotify</b><small>Premium · ₹119 / month</small></div><span className="band Medium">Medium</span></div>
          <div className="hc-bar"><i style={{ width: "34%", background: "#f59e0b" }} /></div>
          <div className="hc-row"><span className="av" style={{ background: "#4f46e5" }}>Y</span><div><b>YouTube Premium</b><small>Individual · ₹149 / month</small></div><span className="band Low">Low</span></div>
          <div className="hc-bar"><i style={{ width: "12%", background: "#22c55e" }} /></div>
          <small className="hc-note">Sample view</small>
        </div>
      </section>
      <section className="steps">
        {STEPS.map((s, i) => (
          <div className="step card" key={i}>
            <span className="step-icon"><Icon name={s.icon} size={22} /></span>
            <b>{s.t}</b>
            <p className="small">{s.d}</p>
          </div>
        ))}
      </section>
    </>
  );
}
