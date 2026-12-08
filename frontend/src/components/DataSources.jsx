import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function DataSources() {
  const [info, setInfo] = useState(null);
  useEffect(() => { api("/datasets").then(setInfo).catch(() => {}); }, []);
  if (!info) return null;
  const { india_csv: india, kaggle } = info.datasets;
  const nVendors = (d) => d.vendors.length;
  const nHikes = (d) => d.vendors.reduce((a, v) => a + Number(v.hikes || 0), 0);
  return (
    <section className="card">
      <h2>Data sources</h2>
      <div className="two">
        <div>
          <b>{india.label}</b>
          <div className="small">{india.rows} events · {nVendors(india)} vendors · {nHikes(india)} price increases · prices in {india.currency}</div>
          <div className="small">Used for each subscription's own price history and for the Indian part of the prior.</div>
        </div>
        <div>
          <b>{kaggle.label}</b>
          {kaggle.loaded ? (
            <>
              <div className="small">{kaggle.rows} events · {nVendors(kaggle)} services · {nHikes(kaggle)} price increases · prices in {kaggle.currency}</div>
              <div className="small">Used for the U.S. comparison charts and, with weight {info.kaggle_weight}, for the category prior (mode: {info.prior_mode}).</div>
            </>
          ) : (
            <div className="small warn">
              {kaggle.error ? `Could not read the file: ${kaggle.error}` : `Not loaded. Download the dataset from Kaggle and save it as ${kaggle.file}, then restart the backend.`}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
