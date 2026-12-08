import { useState } from "react";
import SubscriptionDetail from "./SubscriptionDetail.jsx";
import DataSources from "./DataSources.jsx";
import Evaluation from "./Evaluation.jsx";
import Icon from "../icons.jsx";
import { Donut, Gauge, MiniLine } from "../charts.jsx";
import { BAND, avatarColor, compactRupees, initials, predictedWindow, rupees } from "../api.js";

const CAT_COLORS = ["#4f46e5", "#0ea5a4", "#e11d48", "#f59e0b", "#7c3aed", "#0284c7", "#16a34a", "#c026d3"];

function Kpi({ icon, tone, value, label, sub }) {
  return (
    <div className={`kpi ${tone}`}>
      <span className="kpi-icon"><Icon name={icon} size={20} /></span>
      <div>
        <b>{value}</b>
        <span>{label}</span>
        {sub && <small>{sub}</small>}
      </div>
    </div>
  );
}

function SubCard({ s, onOpen }) {
  const band = BAND[s.band] || { color: "#94a3b8", soft: "#f1f5f9", text: "#475569" };
  return (
    <button className="sub" onClick={() => onOpen(s.plan_id)} style={{ "--accent": band.color }}>
      <div className="sub-top">
        <span className="av" style={{ background: avatarColor(s.vendor) }}>{initials(s.vendor)}</span>
        <div className="sub-name">
          <b>{s.vendor}</b>
          <small>{s.plan} · {s.billing}</small>
        </div>
        {s.band ? <span className={`band ${s.band}`}>{s.band}</span> : <span className="band none">no forecast</span>}
      </div>
      <div className="sub-mid">
        <div>
          <div className="price">{rupees(s.last_price)}<small>/{{ yearly: "yr", annual: "yr", quarterly: "qtr", "half-yearly": "6 mo" }[s.billing] || "mo"}</small></div>
          <MiniLine values={s.spark} color={band.color} />
        </div>
        {s.has_forecast ? <Gauge value={s.r12} color={band.color} label="12 months" /> : <div className="nogauge">not enough history</div>}
      </div>
      {s.has_forecast && (
        <div className="sub-foot">
          <div><small>3 mo</small><b>{Math.round(s.r3 * 100)}%</b></div>
          <div><small>6 mo</small><b>{Math.round(s.r6 * 100)}%</b></div>
          <div><small>Next price</small><b>{rupees(s.pred_price)}</b></div>
        </div>
      )}
      <div className="sub-window">{predictedWindow(s)}</div>
      <span className="sub-cta">Why this risk? <Icon name="arrow" size={15} /></span>
    </button>
  );
}

export default function Dashboard({ data, me, busy, onSync, onDemo, onDelete, onLogout, onRefresh }) {
  const { subscriptions, alerts, events, privacy, summary } = data;
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState("All");
  const shown = subscriptions.filter((s) => filter === "All" || s.band === filter);
  const cats = Object.entries(summary.by_category).map(([label, value], i) => ({ label, value, color: CAT_COLORS[i % CAT_COLORS.length] }));
  const worst = subscriptions.find((s) => s.band === "High");
  return (
    <>
      <section className="toolbar">
        <div className="who-line">
          {data.is_demo ? <span className="pill demo">Demo data</span> : <span className="pill live">Live Gmail</span>}
          {data.last_sync && <small>last sync {data.last_sync}</small>}
        </div>
        <div className="actions">
          {data.is_demo ? (
            <button className="btn" onClick={onDemo} disabled={busy}><Icon name="refresh" /> Restart demo</button>
          ) : (
            <button className="btn primary" onClick={onSync} disabled={busy}><Icon name="refresh" /> Sync Gmail now</button>
          )}
          <button className="btn" onClick={onLogout} disabled={busy}><Icon name="logout" /> Sign out</button>
          <button className="btn danger" onClick={onDelete} disabled={busy}><Icon name="trash" /> Delete my data</button>
        </div>
      </section>

      <section className="kpis">
        <Kpi icon="wallet" tone="indigo" value={compactRupees(summary.monthly_spend)} label="per month on subscriptions" sub={`${subscriptions.length} tracked`} />
        <Kpi icon="trend" tone="amber" value={compactRupees(summary.predicted_extra_per_year)} label="expected extra per year" sub="risk-weighted estimate" />
        <Kpi icon="alert" tone={summary.needs_attention ? "red" : "green"} value={summary.needs_attention} label="need attention (high risk)" sub={`${alerts.length} alert${alerts.length === 1 ? "" : "s"}`} />
        <Kpi icon="shield" tone={privacy.audit_passed ? "green" : "red"} value={privacy.audit_passed ? "PASS" : "FAIL"} label="privacy audit" sub={`${privacy.emails_processed} emails read, 0 stored`} />
      </section>

      <section className="grid2">
        <div className="card">
          <h2><Icon name="bell" /> Alerts</h2>
          {alerts.length === 0 ? (
            <p className="small">No alerts right now. We will tell you when a confirmed or predicted rise matters.</p>
          ) : (
            <ul className="alerts">
              {alerts.map((a, i) => (
                <li key={i} className={a.alert_type}><span className="pill">{a.alert_type}</span><span>{a.message}</span></li>
              ))}
            </ul>
          )}
        </div>
        <div className="card spend">
          <h2><Icon name="wallet" /> Spend by category</h2>
          {cats.length ? (
            <div className="spend-body">
              <Donut data={cats} center={{ value: compactRupees(summary.monthly_spend), label: "per month" }} />
              <ul className="cat-list">
                {cats.map((c) => (
                  <li key={c.label}><i style={{ background: c.color }} />{c.label}<b>{compactRupees(c.value)}</b></li>
                ))}
              </ul>
            </div>
          ) : <p className="small">Nothing to show yet.</p>}
        </div>
      </section>

      <section className="section-head">
        <div>
          <h2>Your subscriptions, ranked by risk</h2>
          <p className="small">Click a card to open the explainable-AI view: price trend, why the risk is what it is, insights and evidence.</p>
        </div>
        <div className="seg" role="tablist">
          {["All", "High", "Medium", "Low"].map((f) => (
            <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
              {f}{f !== "All" && <em>{summary.by_band[f]}</em>}
            </button>
          ))}
        </div>
      </section>

      {shown.length === 0 ? (
        <div className="card"><p className="small">No subscriptions in this group.</p></div>
      ) : (
        <section className="subs">
          {shown.map((s) => <SubCard key={s.plan_id} s={s} onOpen={setSelected} />)}
        </section>
      )}
      {worst && filter === "All" && (
        <p className="small tip"><Icon name="eye" size={15} /> Highest risk right now: <b>{worst.vendor}</b> at {Math.round(worst.r12 * 100)}% within 12 months. Open its card to see the reasons.</p>
      )}

      <Evaluation />
      <DataSources />

      <section className="card">
        <h2><Icon name="lock" /> What PriceWatch stored about you</h2>
        <p className="small">Only these extracted price events and a hash of each processed email. No email text, sender address, recipient or attachment is saved.</p>
        <div className="scroll">
          <table>
            <thead><tr><th>Vendor</th><th>Plan</th><th>Date</th><th>Old</th><th>New</th><th>Type</th><th>Source</th></tr></thead>
            <tbody>
              {events.map((e, i) => (
                <tr key={i}><td>{e.vendor}</td><td>{e.plan}</td><td>{e.event_date}</td><td>{rupees(e.old_price)}</td><td>{rupees(e.new_price)}</td><td>{e.event_type}</td><td>{e.source}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {selected != null && <SubscriptionDetail planId={selected} onClose={() => setSelected(null)} onChanged={onRefresh} />}
    </>
  );
}
