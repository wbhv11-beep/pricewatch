import { useEffect, useState } from "react";
import { BAND, api, avatarColor, initials, monthYear, rupees } from "../api.js";
import { PriceTrendChart, RiskCurveChart, TrendLegend, Waterfall } from "../charts.jsx";

const pct = (x, d = 0) => (x == null ? "-" : `${x >= 0 ? "+" : ""}${(x * 100).toFixed(d)}%`);
const plain = (x, d = 0) => (x == null ? "-" : `${(x * 100).toFixed(d)}%`);

function Card({ title, children, hint }) {
  return (
    <section className="card dcard">
      <h3>{title}</h3>
      {hint && <p className="small">{hint}</p>}
      {children}
    </section>
  );
}

function Stat({ label, value, sub }) {
  return (
    <div className="stat small-stat">
      <b>{value}</b>
      {label}
      {sub && <div className="small">{sub}</div>}
    </div>
  );
}

// Presentational part (also used for the screenshot test): no network calls inside.
export function DetailView({ data, onSaveWalkAway, saving, message, onClose }) {
  const [limit, setLimit] = useState(data.insights.walk_away_price ?? "");
  const f = data.forecast;
  const ins = data.insights;
  return (
    <div className="detail">
      <div className="detail-head">
        <div className="dh-left">
          <span className="av big" style={{ background: avatarColor(data.vendor) }}>{initials(data.vendor)}</span>
          <div>
            <h2>{data.vendor}</h2>
            <div className="small">{data.plan} plan · billed {data.billing} · {data.category}</div>
          </div>
        </div>
        <div className="head-right">
          <span className={`band ${f.band}`} style={{ borderColor: BAND[f.band]?.color }}>{f.band} risk · {Math.round(f.r12 * 100)}%</span>
          <span className={`pill conf-${data.confidence}`}>{data.confidence} confidence</span>
          {onClose && <button className="btn icon-btn" onClick={onClose} aria-label="Close">✕</button>}
        </div>
      </div>

      <Card title="1. Price trend" hint="Every price change we know about. Click or hover a dot for details.">
        <PriceTrendChart points={data.series} forecast={f} currency="₹" today={data.today} />
        <TrendLegend />
        <p className="small">{f.pred_date ? `Predicted next increase: about ${monthYear(f.pred_date)} (80% range ${monthYear(f.lo_date)} to ${monthYear(f.hi_date)}), to roughly ${rupees(f.pred_price)}.` : "The vendor is far beyond its usual gap, so no single date is given."}</p>
      </Card>

      <Card title="2. Insights">
        <div className="cards">
          <Stat label="current price" value={rupees(ins.current_price)} sub={`first record ${rupees(ins.first_price)} (${ins.first_date?.slice(0, 4)})`} />
          <Stat label="total change since first record" value={pct(ins.total_change_pct)} sub={ins.yearly_growth_pct != null ? `about ${pct(ins.yearly_growth_pct, 1)} per year` : ""} />
          <Stat label="price increases so far" value={ins.n_hikes} sub={ins.n_cuts ? `${ins.n_cuts} cut(s)` : "no cuts recorded"} />
          <Stat label="average gap between increases" value={ins.avg_gap_months != null ? `${ins.avg_gap_months} months` : "-"} sub={ins.median_gap_months != null ? `median ${ins.median_gap_months}` : "no gap known yet"} />
          <Stat label="average size of an increase" value={ins.avg_hike_pct != null ? pct(ins.avg_hike_pct) : "-"} sub={ins.min_hike_pct != null ? `range ${pct(ins.min_hike_pct)} to ${pct(ins.max_hike_pct)}` : ""} />
          <Stat label="predicted extra cost per year" value={rupees(Math.max(ins.predicted_extra_per_year, 0))} sub={`if it rises to ${rupees(ins.predicted_price)}`} />
        </div>
        {ins.peers && (
          <p className="small">
            Compared with {ins.peers.n_peer_gaps} gaps of other {data.category} vendors: their typical gap is {ins.peers.category_median_gap_months} months, this vendor's is{" "}
            {ins.peers.own_median_gap_months} months, so it raises prices {ins.peers.own_median_gap_months < ins.peers.category_median_gap_months ? "more" : "less"} often than most.
          </p>
        )}
      </Card>

      <Card title="3. Why this risk? (explainable AI)" hint="The 12-month risk is built from three steps that add up exactly to the final number. Red pushes the risk up, green pulls it down.">
        <Waterfall steps={data.decomposition.steps} total={data.decomposition.total} />
        <ul className="narrative">
          {data.narrative.map((line, i) => (<li key={i}>{line}</li>))}
        </ul>
        <table className="mini">
          <thead><tr><th>Factor</th><th>Value</th><th>What it means</th></tr></thead>
          <tbody>
            {data.drivers.map((d, i) => (<tr key={i}><td>{d.factor}</td><td><b>{d.value}</b></td><td>{d.meaning}</td></tr>))}
          </tbody>
        </table>
      </Card>

      <Card title="4. The risk curve" hint="How the chance of a rise in the next 12 months grows with the time since the last change. The blue line is this vendor; the dashed grey line is the category only. If a vendor's gaps are very irregular the curve flattens or falls: one that has waited very long may simply not raise prices.">
        <RiskCurveChart curve={data.risk_curve} current={data.current} />
      </Card>

      <Card title="5. What if...?" hint="The same model, with one thing changed.">
        <table className="mini">
          <tbody>
            {data.what_if.map((w, i) => (<tr key={i}><td>{w.label}</td><td><b>{plain(w.risk)}</b></td></tr>))}
          </tbody>
        </table>
      </Card>

      {data.ml && (
        <Card title="6. A second opinion: the model trained on the Kaggle dataset" hint={data.ml.note}>
          <div className="cards">
            <Stat label="Kaggle-trained model" value={plain(data.ml.risk)} sub={data.ml.alert ? `above its alert level (${plain(data.ml.threshold)})` : `below its alert level (${plain(data.ml.threshold)})`} />
            <Stat label="survival model (main forecast)" value={plain(f.r12)} sub={data.ml.versus_survival === "similar" ? "the two agree" : `ML is ${Math.abs(data.ml.difference_pts)} points ${data.ml.versus_survival}`} />
          </div>
          {data.ml.reliability && (
            <p className="small"><b>Reality check:</b> in the offline test on the Indian vendors, when this model said {data.ml.reliability.bin}, a price rise really followed
              {" "}{plain(data.ml.reliability.observed_rate)} of the time ({data.ml.reliability.n} cases). Treat this number accordingly.</p>
          )}
          <Waterfall steps={data.ml.steps} total={data.ml.total} finalLabel="= Kaggle model's 12-month risk" />
          <table className="mini">
            <thead><tr><th>What the model looked at</th><th>Value</th><th>Push (log-odds)</th></tr></thead>
            <tbody>
              {data.ml.contributions.map((c, i) => (
                <tr key={i}>
                  <td>{c.label}<div className="small">{c.meaning}</div></td>
                  <td><b>{c.value}</b>{c.clipped ? <div className="small">outside the Kaggle range, treated as {c.used_value}</div> : null}</td>
                  <td className={c.logit_effect >= 0 ? "bad" : "good"}>{c.logit_effect >= 0 ? "+" : ""}{c.logit_effect.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small">
            Logistic regression ({data.ml.feature_set.replace("_", "-")} features) trained on {data.ml.n_train} monthly snapshots of {data.ml.n_services} U.S. services
            (Kaggle file, data up to {data.ml.data_end ? new Date(data.ml.data_end).toLocaleDateString("en-GB", { month: "short", year: "numeric" }) : "?"}).
            The pushes add up exactly: the typical starting level plus every push gives the model's score, which is then turned into the probability above.
            {data.ml.any_clipped ? " One or more inputs were outside the range seen in training and were clipped to it." : ""}
          </p>
        </Card>
      )}

      {data.us_comparison && (
        <Card title={`7. The same service in the U.S. (${data.us_comparison.service})`} hint={`From the Kaggle dataset, prices in US dollars: ${data.us_comparison.source}.`}>
          <PriceTrendChart points={data.us_comparison.series.map((p) => ({ ...p, source: "Kaggle dataset" }))} forecast={null} currency="$" today={data.today} decimals />
          <p className="small">
            U.S. price went from ${data.us_comparison.first_price} to ${data.us_comparison.current_price} ({pct(data.us_comparison.total_change_pct)}) with {data.us_comparison.n_hikes} increase{data.us_comparison.n_hikes === 1 ? "" : "s"}
            {data.us_comparison.avg_gap_months != null
              ? (data.us_comparison.n_hikes === 1 ? `, after ${data.us_comparison.avg_gap_months} months at the launch price` : `, on average every ${data.us_comparison.avg_gap_months} months`)
              : ""}.
            {data.us_comparison.data_through ? ` The Kaggle file ends around ${new Date(data.us_comparison.data_through).toLocaleDateString("en-GB", { month: "short", year: "numeric" })}; the flat line after that is the last known price, not new data.` : ""}
          </p>
        </Card>
      )}

      <Card title="Set a walk-away price" hint="The most you are willing to pay. You get a recommendation if an announced or predicted price goes above it.">
        <div className="walk">
          <label>₹ <input type="number" min="1" value={limit} onChange={(e) => setLimit(e.target.value)} placeholder="e.g. 1800" /></label>
          <button className="btn primary" disabled={saving || !limit} onClick={() => onSaveWalkAway(Number(limit))}>Save</button>
          <button className="btn" disabled={saving} onClick={() => { setLimit(""); onSaveWalkAway(null); }}>Clear</button>
          {message && <span className="small">{message}</span>}
        </div>
      </Card>

      <Card title="Evidence: the events behind these numbers" hint="Nothing here is invented: every row comes from a source or from your own emails.">
        <div className="scroll">
          <table className="mini">
            <thead><tr><th>Date</th><th>Change</th><th>Type</th><th>Source</th><th>Verification</th><th>Links</th></tr></thead>
            <tbody>
              {data.evidence.map((ev, i) => (
                <tr key={i}>
                  <td>{ev.date}</td>
                  <td>{ev.old_price ? `${rupees(ev.old_price)} → ` : ""}{rupees(ev.new_price)}</td>
                  <td>{ev.type.replace("_", " ")}</td>
                  <td>{ev.source}</td>
                  <td className="small">{ev.verification || "-"}</td>
                  <td className="small">{(ev.urls || "").split(";").filter(Boolean).map((u, k) => (<a key={k} href={u.trim()} target="_blank" rel="noreferrer">source {k + 1} </a>))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="About this model">
        <ul className="small">
          <li>Gaps between price increases are modelled with a log-normal curve; its centre blends this vendor's history with its category ({data.model.prior}).</li>
          <li>History used: {data.model.history}. Prior mode: {data.model.prior_mode} (U.S. gaps count {data.model.kaggle_weight}× as much as Indian gaps).</li>
          <li>Risk bands: Low {data.model.bands.low}, Medium {data.model.bands.medium}, High {data.model.bands.high}. Alert threshold {Math.round(data.model.alert_threshold * 100)}%.</li>
          <li>Very few price events exist per vendor, so every prediction is uncertain. Treat the output as a guide, not a promise.</li>
        </ul>
      </Card>
    </div>
  );
}

// Container: loads the explanation from the backend.
export default function SubscriptionDetail({ planId, onClose, onChanged }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  async function load() {
    try {
      setData(await api(`/subscriptions/${planId}/explain`));
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => { load(); }, [planId]);

  async function saveWalkAway(price) {
    setSaving(true);
    setMessage("");
    try {
      await api(`/subscriptions/${planId}/walk-away`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ price }) });
      setMessage(price == null ? "Limit cleared." : `Limit saved: ${rupees(price)}. Check the alerts on the dashboard.`);
      if (onChanged) await onChanged();
      await load();
    } catch (e) {
      setMessage(e.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="overlay" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        {error ? <div className="banner error">{error} <button className="btn" onClick={onClose}>Close</button></div>
          : !data ? <p>Loading explanation...</p>
          : <DetailView data={data} onSaveWalkAway={saveWalkAway} saving={saving} message={message} onClose={onClose} />}
      </div>
    </div>
  );
}
