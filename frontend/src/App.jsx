import { useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./icons.jsx";
import Landing from "./components/Landing.jsx";
import Dashboard from "./components/Dashboard.jsx";

const NO_AUTO = "pricewatch_no_auto_demo";
const flag = (set) => {
  try {
    if (set === true) sessionStorage.setItem(NO_AUTO, "1");
    return sessionStorage.getItem(NO_AUTO) === "1";
  } catch (e) {
    return false;
  }
};

export default function App() {
  const [me, setMe] = useState(null);
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [down, setDown] = useState("");

  async function loadDashboard() {
    setData(await api("/dashboard"));
  }

  async function startDemoQuiet() {
    await api("/demo/start", { method: "POST" });
    await loadDashboard();
    setMe(await api("/me"));
  }

  async function refresh() {
    try {
      setDown("");
      const m = await api("/me");
      setMe(m);
      if (m.logged_in) await loadDashboard();
      else {
        setData(null);
        // First visit: open the demo dashboard straight away so the page is never empty.
        if (m.auto_demo && !flag()) {
          setBusy("Preparing your demo dashboard...");
          try {
            await startDemoQuiet();
          } finally {
            setBusy("");
          }
        }
      }
    } catch (e) {
      setDown(e.message);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function run(label, fn) {
    setBusy(label);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }

  const startDemo = () =>
    run("Loading demo data...", async () => {
      const r = await api("/demo/start", { method: "POST" });
      setNotice(`Demo loaded: ${r.stats.listed} emails read, ${r.stats.skipped} skipped, ${r.stats.stored} stored.`);
      await refresh();
    });

  const syncGmail = () =>
    run("Reading your subscription emails...", async () => {
      const r = await api("/sync", { method: "POST" });
      const s = r.stats;
      const found = (s.vendors || []).length ? ` New: ${s.vendors.join(", ")}.`
        : s.duplicates ? ` Nothing new: ${s.duplicates} were already saved by an earlier sync.` : " No subscription emails matched yet.";
      setNotice(`Gmail sync done: ${s.listed} emails listed, ${s.bodies_fetched} read in full, ${s.stored} new.${found}`);
      await refresh();
    });

  const deleteMyData = () => {
    if (!window.confirm("This revokes access to your Gmail and permanently deletes all your PriceWatch data. Continue?")) return;
    run("Deleting your data...", async () => {
      await api("/disconnect", { method: "POST" });
      flag(true);
      setNotice("All your data was deleted and Gmail access was revoked.");
      await refresh();
    });
  };

  const logout = () =>
    run("Signing out...", async () => {
      await api("/logout", { method: "POST" });
      flag(true);
      await refresh();
    });

  if (down) {
    return (
      <div className="page">
        <Header />
        <section className="card down">
          <Icon name="alert" size={34} />
          <h2>The PriceWatch backend is not reachable</h2>
          <p>The page loaded, but it could not talk to the server, so there is nothing to show yet. Check these in order:</p>
          <ol>
            <li>Is the backend running? In a terminal: <code>cd backend</code>, activate <code>.venv</code>, then <code>uvicorn app.main:app --reload --port 8000</code></li>
            <li>Open <a href="http://localhost:8000/api/health" target="_blank" rel="noreferrer">localhost:8000/api/health</a>. It should say <code>"database": "ok"</code>. If it says an error, PostgreSQL is not running or the password in <code>backend/.env</code> is wrong.</li>
            <li>Is the frontend started with <code>npm run dev</code> (port 5173)?</li>
          </ol>
          <p className="small">Technical detail: {down}</p>
          <button className="btn primary" onClick={refresh}><Icon name="refresh" /> Try again</button>
        </section>
      </div>
    );
  }

  return (
    <div className="page">
      <Header right={data && <span className="who">{data.email}</span>} />
      {busy && <div className="banner busy"><span className="spin" /> {busy}</div>}
      {error && <div className="banner error">{error}</div>}
      {notice && <div className="banner ok"><Icon name="check" /> {notice}</div>}
      {!me ? (
        <div className="loading"><span className="spin big" /> Loading...</div>
      ) : !me.logged_in ? (
        busy ? null : <Landing me={me} onDemo={startDemo} busy={!!busy} />
      ) : data ? (
        <Dashboard data={data} me={me} busy={!!busy} onSync={syncGmail} onDemo={startDemo} onDelete={deleteMyData} onLogout={logout} onRefresh={loadDashboard} />
      ) : (
        <div className="loading"><span className="spin big" /> Loading your dashboard...</div>
      )}
      <footer className="foot">PriceWatch · capstone project · prices in INR · predictions are estimates, not promises</footer>
    </div>
  );
}

function Header({ right }) {
  return (
    <header className="top">
      <div className="brand">
        <span className="logo"><Icon name="trend" size={20} stroke={2.4} /></span>
        <div>
          <h1>PriceWatch</h1>
          <span className="tag">Know about subscription price hikes before they happen</span>
        </div>
      </div>
      {right}
    </header>
  );
}
