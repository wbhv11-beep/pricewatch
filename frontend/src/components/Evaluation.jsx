import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function Evaluation() {
  const [ev, setEv] = useState(null);
  useEffect(() => { api("/evaluation").then(setEv).catch(() => {}); }, []);
  if (!ev) return null;
  if (!ev.available) {
    return (
      <section className="card">
        <h2>Model accuracy</h2>
        <p className="small">Not measured yet. In the backend folder run <code>python -m evaluation.run_evaluation</code> and reload.</p>
      </section>
    );
  }
  const p = Object.values(ev.prior_comparison).find((m) => m) || {};
  const PRIORS = { P1: "India only", P2: "India + Kaggle", P3: "Kaggle only" };
  const chosenKey = (ev.prior_decision && ev.prior_decision.chosen || "").split(" ")[0];
  const chosen = ev.prior_comparison[chosenKey];
  return (
    <section className="card">
      <h2>Model accuracy (leave-one-vendor-out test)</h2>
      <p className="small">
        Each vendor is held out in turn and the model predicts "price rise within {ev.horizon_months} months?" month by month, using only data from before that month.
        {" "}{p.n_vendors} vendors, {p.n_snapshots} predictions, a rise really followed in {Math.round((p.base_rate || 0) * 100)}% of them. Generated {ev.generated_on}.
      </p>
      <div className="scroll">
        <table className="mini">
          <thead><tr><th>Goal (from the report)</th><th>Result</th><th>Met?</th></tr></thead>
          <tbody>
            {(ev.success_criteria || []).map((c) => (
              <tr key={c.id}><td>{c.id}: {c.target}</td><td>{c.value}</td><td className={c.met ? "good" : "bad"}>{c.met ? "yes" : "not yet"}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small">
        Prior used by the model: {PRIORS[chosenKey.slice(0, 2)] || "India only"}{ev.kaggle_loaded ? "" : " (Kaggle file not loaded)"}.
        {" "}Honest reading: with so few price events per vendor, every number has wide uncertainty.
        {chosen && chosen.brier_skill_score < 0 ? " The percentages are still worse than always guessing the average rate (negative Brier skill)." : ""}
        {ev.kaggle_loaded ? "" : " Loading the Kaggle dataset is expected to improve the test."}
      </p>
      {ev.ml && <MlComparison ml={ev.ml} />}
    </section>
  );
}

const ML_ROWS = [
  ["logistic_ratio", "Logistic regression, 2 ratio features"],
  ["logistic_scale_free", "Logistic regression, 4 scale-free features"],
  ["logistic_full", "Logistic regression, all 8 features"],
  ["gradient_boosting", "Gradient boosting (comparison)"],
];

function MlComparison({ ml }) {
  const a = ml.within_kaggle, b = ml.transfer_to_india, m = ml.model;
  const depIndia = b["logistic_" + m.feature_set], sv = b.survival_model_P2;
  const cell = (x) => (x ? `${x.f1} / ${x.brier_skill_score}` : "-");
  return (
    <div>
      <h3>Model trained on the Kaggle dataset</h3>
      <p className="small">
        Trained only on the Kaggle price history ({m.n_train} monthly snapshots, {m.services.length} services). The table shows F1 / Brier skill score.
        <b> Within Kaggle</b>: each U.S. service is held out in turn. <b>Kaggle to India</b>: trained on the U.S. data, tested on the Indian vendors it has never seen.
        Deployed type: {m.feature_set.replace("_", "-")} features. Generated {ml.generated_on}.
      </p>
      <div className="scroll">
        <table className="mini">
          <thead><tr><th>Model</th><th>Within Kaggle</th><th>Kaggle to India</th></tr></thead>
          <tbody>
            {ML_ROWS.map(([k, label]) => (
              <tr key={k}><td>{label}{k === "logistic_" + m.feature_set ? " (deployed)" : ""}</td><td>{cell(a[k])}</td><td>{cell(b[k])}</td></tr>
            ))}
            <tr><td><b>Survival model (main forecast)</b></td><td>{cell(a.survival_model)}</td><td>{cell(b.survival_model_P2)}</td></tr>
          </tbody>
        </table>
      </div>
      <p className="small">
        Honest reading: the Kaggle file holds only {m.n_positive} snapshots followed by a price increase, so every number here is uncertain.
        {depIndia && sv && depIndia.f1 < sv.f1
          ? " On the Indian vendors the Kaggle-trained model scores lower than the survival model, so it is shown as a second opinion and does not trigger alerts."
          : " It is shown as a second opinion and does not trigger alerts."}
      </p>
    </div>
  );
}
