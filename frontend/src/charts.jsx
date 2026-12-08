import { useState } from "react";

// Hand-made SVG charts (no chart library). All scale to the width of their container.
const COLORS = { launch: "#64748b", increase: "#ef4444", restructure_increase: "#f97316", cut: "#16a34a" };
const TYPE_LABEL = { launch: "first price", increase: "increase", restructure_increase: "increase (plan restructure)", cut: "cut" };
const BRAND = "#4f46e5";

const fmtMoney = (x, sym) => `${sym}${Math.round(x).toLocaleString("en-IN")}`;
const fmtMoney2 = (x, sym) => `${sym}${Number(x).toFixed(2)}`;
const monthYear = (t) => new Date(t).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

function niceYearTicks(t0, t1) {
  const y0 = new Date(t0).getFullYear();
  const y1 = new Date(t1).getFullYear();
  const step = Math.max(1, Math.ceil((y1 - y0) / 7));
  const ticks = [];
  for (let y = y0 + 1; y <= y1; y += step) ticks.push(new Date(`${y}-01-01`).getTime());
  return ticks;
}

/* Price over time as a step line with an area fill. Hover a dot for details.
   Red = increase, green = cut, hollow = announced future price; dashed line + band = predicted next increase. */
export function PriceTrendChart({ points, forecast, currency = "₹", today, decimals = false }) {
  const [hover, setHover] = useState(null);
  const W = 760, H = 300, L = 64, R = 18, T = 18, B = 36;
  const money = decimals ? fmtMoney2 : fmtMoney;
  const pts = points.map((p) => ({ ...p, t: new Date(p.date).getTime() })).sort((a, b) => a.t - b.t);
  if (pts.length === 0) return null;
  const nowT = today ? new Date(today).getTime() : Date.now();
  const predT = forecast && forecast.pred_date ? new Date(forecast.pred_date).getTime() : null;
  const hiT = forecast && forecast.hi_date ? new Date(forecast.hi_date).getTime() : null;
  const rawMax = Math.max(...pts.map((p) => p.t), nowT, predT || 0);
  const x0 = pts[0].t;
  const x1 = rawMax + (rawMax - x0 || 1) * 0.06;
  const prices = pts.map((p) => p.price).concat(forecast && forecast.pred_price ? [forecast.pred_price] : []);
  const yMax = Math.max(...prices) * 1.18;
  const X = (t) => L + ((t - x0) / (x1 - x0)) * (W - L - R);
  const Y = (v) => T + (1 - v / yMax) * (H - T - B);
  const past = pts.filter((p) => !p.future);
  let path = "";
  past.forEach((p, i) => { path += i === 0 ? `M${X(p.t)},${Y(p.price)}` : ` H${X(p.t)} V${Y(p.price)}`; });
  const lastPast = past[past.length - 1];
  const endX = X(Math.max(nowT, lastPast.t));
  path += ` H${endX}`;
  const area = `${path} V${Y(0)} H${X(past[0].t)} Z`;
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * yMax);
  const bandL = predT && forecast.lo_date ? X(new Date(forecast.lo_date).getTime()) : null;
  const bandR = hiT ? Math.min(X(hiT), W - R) : null;
  const px = predT ? Math.min(X(predT), W - R - 6) : null;
  const gid = `g${Math.abs(Math.round(x0 / 1e7)) % 9999}${pts.length}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Price trend chart" onMouseLeave={() => setHover(null)}>
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={BRAND} stopOpacity="0.22" />
          <stop offset="100%" stopColor={BRAND} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      {yTicks.map((v, i) => (
        <g key={i}>
          <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#e8ecf4" />
          <text x={L - 8} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#64748b">{money(v, currency)}</text>
        </g>
      ))}
      {niceYearTicks(x0, x1).map((t) => (
        <g key={t}>
          <text x={X(t)} y={H - B + 18} textAnchor="middle" fontSize="11" fill="#64748b">{new Date(t).getFullYear()}</text>
          <line x1={X(t)} x2={X(t)} y1={T} y2={H - B} stroke="#f1f4f9" />
        </g>
      ))}
      {bandL != null && bandR != null && bandR > bandL && (
        <g>
          <rect x={bandL} y={T} width={bandR - bandL} height={H - T - B} fill="#ef4444" opacity="0.09" rx="4" />
          <text x={bandL + 5} y={H - B - 8} fontSize="10" fill="#b91c1c">80% range{hiT > x1 ? " →" : ""}</text>
        </g>
      )}
      <path d={area} fill={`url(#${gid})`} />
      <path d={path} fill="none" stroke={BRAND} strokeWidth="2.6" strokeLinejoin="round" />
      <line x1={X(nowT)} x2={X(nowT)} y1={T} y2={H - B} stroke={BRAND} strokeDasharray="3 4" opacity="0.45" />
      <text x={X(nowT) - 4} y={T + 10} fontSize="10" fill={BRAND} textAnchor="end">today</text>
      {predT && forecast.pred_price && (
        <g>
          <line x1={X(lastPast.t)} y1={Y(lastPast.price)} x2={px} y2={Y(forecast.pred_price)} stroke="#ef4444" strokeWidth="2" strokeDasharray="6 5" />
          <polygon points={`${px},${Y(forecast.pred_price) - 9} ${px + 8},${Y(forecast.pred_price)} ${px},${Y(forecast.pred_price) + 9} ${px - 8},${Y(forecast.pred_price)}`} fill="#ef4444" stroke="#fff" strokeWidth="1.5">
            <title>{`Predicted: about ${money(forecast.pred_price, currency)} around ${monthYear(predT)}`}</title>
          </polygon>
          <text x={px - 12} y={Y(forecast.pred_price) - 8} fontSize="11.5" fontWeight="700" fill="#b91c1c" textAnchor="end">predicted {money(forecast.pred_price, currency)}</text>
        </g>
      )}
      {pts.map((p, i) => (
        <g key={i} onMouseEnter={() => setHover(i)}>
          <circle cx={X(p.t)} cy={Y(p.price)} r="14" fill="transparent" />
          <circle cx={X(p.t)} cy={Y(p.price)} r={hover === i ? 7 : 5.5} fill={p.future ? "#fff" : COLORS[p.type] || BRAND}
            stroke={p.future ? COLORS[p.type] || BRAND : "#fff"} strokeWidth="2" strokeDasharray={p.future ? "2 2" : undefined} />
        </g>
      ))}
      {hover != null && (() => {
        const p = pts[hover];
        const cx = X(p.t), cy = Y(p.price);
        const bw = 176, bx = cx > W - bw - 24 ? cx - bw - 12 : cx + 12, by = Math.max(T, cy - 52);
        return (
          <g pointerEvents="none">
            <rect x={bx} y={by} width={bw} height="50" rx="8" fill="#0f172a" opacity="0.94" />
            <text x={bx + 10} y={by + 18} fontSize="12" fontWeight="700" fill="#fff">{money(p.price, currency)} · {TYPE_LABEL[p.type] || p.type}{p.future ? " (announced)" : ""}</text>
            <text x={bx + 10} y={by + 36} fontSize="11" fill="#cbd5e1">{new Date(p.date).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</text>
          </g>
        );
      })()}
    </svg>
  );
}

export function TrendLegend() {
  return (
    <div className="legend">
      {Object.entries(COLORS).map(([k, c]) => (<span key={k}><i style={{ background: c }} /> {TYPE_LABEL[k]}</span>))}
      <span><i className="hollow" /> announced (future)</span>
      <span><i className="diamond" /> predicted next increase</span>
    </div>
  );
}

/* Tiny trend line for the subscription cards. */
export function Sparkline({ points, color = BRAND, width = 150, height = 44 }) {
  const pts = points.map((p) => ({ t: new Date(p.date).getTime(), v: p.price }));
  if (pts.length < 2) return <svg width={width} height={height} className="spark" />;
  const x0 = pts[0].t, x1 = Math.max(Date.now(), pts[pts.length - 1].t);
  const vMax = Math.max(...pts.map((p) => p.v)) * 1.08;
  const X = (t) => 3 + ((t - x0) / (x1 - x0 || 1)) * (width - 8);
  const Y = (v) => 4 + (1 - v / vMax) * (height - 8);
  let d = "";
  pts.forEach((p, i) => { d += i === 0 ? `M${X(p.t)},${Y(p.v)}` : ` H${X(p.t)} V${Y(p.v)}`; });
  d += ` H${X(x1)}`;
  const last = pts[pts.length - 1];
  const gid = `s${pts.length}${Math.round(vMax)}${Math.round(x0 / 1e8)}`;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="spark" aria-hidden="true">
      <defs><linearGradient id={gid} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={color} stopOpacity="0.25" /><stop offset="100%" stopColor={color} stopOpacity="0" /></linearGradient></defs>
      <path d={`${d} V${height} H${X(x0)} Z`} fill={`url(#${gid})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
      <circle cx={X(x1)} cy={Y(last.v)} r="3.5" fill={color} stroke="#fff" strokeWidth="1.5" />
    </svg>
  );
}

/* Round gauge showing a percentage (the 12-month risk). */
export function Gauge({ value, color, size = 92, label }) {
  const r = (size - 14) / 2, C = 2 * Math.PI * r, v = Math.max(0, Math.min(1, value || 0));
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="gauge" role="img" aria-label={`${Math.round(v * 100)} percent`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#eef1f7" strokeWidth="9" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth="9" strokeLinecap="round"
        strokeDasharray={`${C * v} ${C}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} style={{ transition: "stroke-dasharray .8s ease" }} />
      <text x="50%" y="48%" textAnchor="middle" dominantBaseline="central" fontSize={size * 0.24} fontWeight="800" fill="#0f172a">{Math.round(v * 100)}%</text>
      {label && <text x="50%" y="70%" textAnchor="middle" fontSize={size * 0.11} fill="#64748b">{label}</text>}
    </svg>
  );
}

/* Donut chart with a legend list. data = [{label, value, color}] */
export function Donut({ data, size = 170, center }) {
  const total = data.reduce((a, d) => a + d.value, 0) || 1;
  const r = (size - 28) / 2, C = 2 * Math.PI * r;
  let acc = 0;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="donut" role="img" aria-label="Spend by category">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#eef1f7" strokeWidth="22" />
      {data.map((d, i) => {
        const len = (d.value / total) * C;
        const seg = (
          <circle key={i} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={d.color} strokeWidth="22"
            strokeDasharray={`${Math.max(len - 2, 0)} ${C}`} strokeDashoffset={-acc} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
        );
        acc += len;
        return seg;
      })}
      {center && (<>
        <text x="50%" y="47%" textAnchor="middle" fontSize="19" fontWeight="800" fill="#0f172a">{center.value}</text>
        <text x="50%" y="62%" textAnchor="middle" fontSize="10.5" fill="#64748b">{center.label}</text>
      </>)}
    </svg>
  );
}

/* Risk of a price increase within 12 months, as a function of the months since the last change. */
export function RiskCurveChart({ curve, current }) {
  const W = 760, H = 280, L = 56, R = 18, T = 14, B = 44;
  const maxE = curve[curve.length - 1].e;
  const yMax = Math.min(1, Math.max(0.6, ...curve.map((c) => Math.max(c.vendor_model, c.category_only)), current.risk) * 1.1);
  const X = (e) => L + (e / maxE) * (W - L - R);
  const Y = (v) => T + (1 - v / yMax) * (H - T - B);
  const line = (key) => curve.map((c, i) => `${i ? "L" : "M"}${X(c.e)},${Y(c[key])}`).join(" ");
  const zones = [[0, 0.2, "#ecfdf3", "Low"], [0.2, 0.4, "#fffbeb", "Medium"], [0.4, 1, "#fef2f2", "High"]];
  const xt = []; for (let m = 0; m <= maxE; m += 12) xt.push(m);
  const yt = [0, 0.2, 0.4, 0.6, 0.8, 1].filter((v) => v <= yMax + 1e-9);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Risk curve">
      {zones.map(([a, b, color, label]) => {
        const lo = Math.min(a, yMax), hi = Math.min(b, yMax);
        if (hi <= lo) return null;
        return (<g key={label}><rect x={L} y={Y(hi)} width={W - L - R} height={Y(lo) - Y(hi)} fill={color} /><text x={W - R - 8} y={Y(hi) + 15} textAnchor="end" fontSize="10.5" fill="#94a3b8">{label}</text></g>);
      })}
      {yt.map((v) => (<text key={v} x={L - 8} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#64748b">{Math.round(v * 100)}%</text>))}
      {xt.map((m) => (<g key={m}><line x1={X(m)} x2={X(m)} y1={H - B} y2={H - B + 4} stroke="#94a3b8" /><text x={X(m)} y={H - B + 18} textAnchor="middle" fontSize="11" fill="#64748b">{m}</text></g>))}
      <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="#94a3b8" />
      <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" fontSize="11.5" fill="#475569">months since the last price change</text>
      <text x={14} y={(T + H - B) / 2} fontSize="11.5" fill="#475569" transform={`rotate(-90 14 ${(T + H - B) / 2})`} textAnchor="middle">chance of a rise in 12 months</text>
      <path d={line("category_only")} fill="none" stroke="#94a3b8" strokeWidth="2" strokeDasharray="5 4" />
      <path d={line("vendor_model")} fill="none" stroke={BRAND} strokeWidth="3" strokeLinejoin="round" />
      <line x1={X(current.e)} x2={X(current.e)} y1={T} y2={H - B} stroke="#ef4444" strokeDasharray="4 4" />
      <circle cx={X(current.e)} cy={Y(current.risk)} r="7" fill="#ef4444" stroke="#fff" strokeWidth="2.5" />
      <text x={Math.min(X(current.e) + 10, W - R - 96)} y={Math.max(Y(current.risk) - 12, T + 14)} fontSize="12.5" fill="#b91c1c" fontWeight="800">you are here: {(current.risk * 100).toFixed(0)}%</text>
    </svg>
  );
}

/* The 12-month risk as 3 additive steps: start + time effect + vendor effect = final risk. */
export function Waterfall({ steps, total, finalLabel = "= Final 12-month risk" }) {
  const W = 760, rowH = 50, L = 4;
  const H = (steps.length + 1) * rowH + 8;
  const maxV = Math.max(0.6, total * 1.3, ...steps.map((s) => Math.abs(s.value)));
  const scale = (v) => (v / maxV) * (W - 330);
  let cum = 0;
  const bars = steps.map((s) => { const from = s.kind === "start" ? 0 : cum; cum = s.kind === "start" ? s.value : cum + s.value; return { ...s, from, to: cum }; });
  const x0 = 150;
  const pct = (v, sign) => `${sign && v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}${sign ? " pts" : "%"}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Why this risk">
      {bars.map((b, i) => {
        const y = 6 + i * rowH;
        const a = Math.min(b.from, b.to), len = Math.abs(b.to - b.from);
        const color = b.kind === "start" ? "#64748b" : b.value >= 0 ? "#ef4444" : "#16a34a";
        const w = Math.max(scale(len), 3);
        return (
          <g key={i}>
            <text x={L} y={y + 13} fontSize="12.5" fill="#1e293b">{b.label}</text>
            <rect x={x0 + scale(a)} y={y + 20} width={w} height="18" fill={color} rx="4" />
            <text x={x0 + scale(a) + w + 8} y={y + 34} fontSize="12.5" fontWeight="800" fill={color}>{pct(b.value, b.kind !== "start")}</text>
          </g>
        );
      })}
      {(() => {
        const y = 6 + bars.length * rowH; const w = Math.max(scale(total), 3);
        return (<g><text x={L} y={y + 13} fontSize="12.5" fontWeight="800" fill="#312e81">{finalLabel}</text><rect x={x0} y={y + 20} width={w} height="18" fill="#312e81" rx="4" /><text x={x0 + w + 8} y={y + 34} fontSize="12.5" fontWeight="800" fill="#312e81">{pct(total, false)}</text></g>);
      })()}
    </svg>
  );
}

/* Mini step line for subscription cards, from a plain list of prices (oldest first). */
export function MiniLine({ values, color = BRAND, width = 150, height = 44 }) {
  if (!values || values.length < 2) return <div className="spark-empty" style={{ width, height }}>no history</div>;
  const vMax = Math.max(...values) * 1.1, vMin = Math.min(...values) * 0.9;
  const n = values.length;
  const X = (i) => 3 + (i / (n - 1)) * (width - 8);
  const Y = (v) => 5 + (1 - (v - vMin) / (vMax - vMin || 1)) * (height - 10);
  let d = "";
  values.forEach((v, i) => { d += i === 0 ? `M${X(i)},${Y(v)}` : ` H${X(i)} V${Y(v)}`; });
  const gid = `m${n}${Math.round(vMax)}${color.slice(1)}`;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="spark" aria-hidden="true">
      <defs><linearGradient id={gid} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={color} stopOpacity="0.28" /><stop offset="100%" stopColor={color} stopOpacity="0" /></linearGradient></defs>
      <path d={`${d} V${height} H${X(0)} Z`} fill={`url(#${gid})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
      <circle cx={X(n - 1)} cy={Y(values[n - 1])} r="3.5" fill={color} stroke="#fff" strokeWidth="1.5" />
    </svg>
  );
}
