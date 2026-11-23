"use client";

import { useEffect, useState } from "react";

type Kind = "partner" | "restaurant";
type Field = {
  key: string;
  label: string;
  kind: string;
  required: boolean;
  basis: string;
  requirement_scope?: string;
  source_url?: string;
};
type Evidence = {
  id: string;
  field_key: string;
  filename: string;
  status: string;
  perpetual: boolean;
  expires_on: string | null;
  review_reason: string | null;
};
type Profile = {
  version: number;
  subject_id?: string;
  status: string;
  eligible: boolean;
  city_name: string;
  state_code: string;
  authority_code: string;
  fields: Field[];
  values: Record<string, string>;
  documents: Evidence[];
  issues: { field: string; reason: string }[];
  review_history?: {
    action: string;
    reason: string;
    version: number;
    created_at: string;
  }[];
};
type QueueItem = {
  id: string;
  subject_id: string;
  status: string;
  version: number;
  city_id: string;
};
async function api(path: string, body?: unknown) {
  const response = await fetch(`/api/backend/api/v1/compliance/${path}`, {
    method: body === undefined ? "GET" : "POST",
    cache: "no-store",
    headers:
      body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok)
    throw new Error(
      payload.error?.message ?? payload.detail ?? "Request failed",
    );
  return payload;
}
export default function ComplianceConsole() {
  const [cities, setCities] = useState<{ id: string; name: string }[]>([]);
  const [city, setCity] = useState("");
  const [catalog, setCatalog] = useState<Record<Kind, Field[]>>({
    partner: [],
    restaurant: [],
  });
  const [kind, setKind] = useState<Kind>("restaurant");
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [selected, setSelected] = useState<QueueItem | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [method, setMethod] = useState("official_portal");
  const [verification, setVerification] = useState("");
  const [document, setDocument] = useState<Evidence | null>(null);
  useEffect(() => {
    let active = true;
    Promise.all([
      fetch("/api/backend/api/v1/geo/cities?limit=100", {
        cache: "no-store",
      }).then(async (r) => {
        if (!r.ok) throw new Error("Unable to load cities");
        return r.json();
      }),
      api("catalog"),
    ])
      .then(([c, f]) => {
        if (active) {
          setCities(c.items);
          setCatalog(f.fields);
        }
      })
      .catch((e) => {
        if (active) setError(String(e));
      });
    return () => {
      active = false;
    };
  }, []);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function loadQueue() {
    const data = await api(
      `review-queue?kind=${kind}${city ? `&city_id=${city}` : ""}`,
    );
    setQueue(data.items);
    setSelected(null);
    setProfile(null);
    setDocument(null);
  }
  async function open(item: QueueItem) {
    const data = await api(`${kind}/${item.subject_id}/review`);
    setSelected(item);
    setProfile(data);
    setDocument(null);
  }
  async function decision(value: string) {
    if (!selected || !profile) return;
    await api(
      document
        ? `documents/${document.id}/decision`
        : `${kind}/${selected.subject_id}/decision`,
      {
        expected_version: profile.version,
        decision: value,
        reason,
        verification_method: document ? method : null,
        verification_reference: document ? verification : null,
      },
    );
    await open(selected);
    setReason("");
    setVerification("");
  }
  const box = {
    padding: 18,
    border: "1px solid #ddd",
    borderRadius: 8,
    marginBottom: 20,
  } as const;
  const input = {
    display: "block",
    width: "100%",
    padding: 8,
    marginTop: 4,
    marginBottom: 12,
    boxSizing: "border-box",
  } as const;
  return (
    <main
      style={{
        maxWidth: 1300,
        margin: "auto",
        padding: 24,
        fontFamily: "system-ui",
      }}
    >
      <a href="/workspace">Back to administration</a>
      <h1>Compliance and document verification</h1>
      <p>
        Independent review of private delivery partner and restaurant records.
        Uploads are never automatically verified. One common Quickbuddy
        information and approval policy applies across all cities and states.
      </p>
      {error && (
        <p role="alert" style={{ padding: 12, border: "1px solid" }}>
          {error}
        </p>
      )}
      <label>
        Review queue city filter (optional)
        <select
          style={input}
          value={city}
          disabled={busy}
          onChange={(e) => {
            setCity(e.target.value);
            setProfile(null);
            setSelected(null);
            setQueue([]);
          }}
        >
          <option value="">Choose a city / all review queues</option>
          {cities.map((c) => (
            <option value={c.id} key={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      <section style={box}>
        <h2>Common compliance requirements</h2>
        <p>The same information catalog applies in every city and state. All information and evidence can be collected. Required fields follow business, vehicle and employment details, with independent document verification and final approval.</p>
        <p>These are Quickbuddy onboarding requirements. Approval does not constitute legal certification.</p>
        {(["restaurant", "partner"] as Kind[]).map((subject) => (
          <details key={subject}>
            <summary>{subject === "restaurant" ? "Restaurant" : "Delivery partner"} information checklist</summary>
            <ul>{catalog[subject].map((field) => <li key={field.key}>{field.label}</li>)}</ul>
          </details>
        ))}
      </section>
      <section style={box}>
        <h2>Review queue</h2>
        <label>
          Subject
          <select
            style={input}
            value={kind}
            disabled={busy}
            onChange={(e) => {
              setKind(e.target.value as Kind);
              setQueue([]);
              setProfile(null);
              setSelected(null);
            }}
          >
            <option value="restaurant">Restaurants</option>
            <option value="partner">Delivery partners</option>
          </select>
        </label>
        <button disabled={busy} onClick={() => run(loadQueue)}>
          Load records
        </button>
        <ul>
          {queue.map((item) => (
            <li key={item.id}>
              <button disabled={busy} onClick={() => run(() => open(item))}>
                {item.subject_id} · {item.status} · v{item.version}
              </button>
            </li>
          ))}
        </ul>
      </section>
      {profile && (
        <section style={box}>
          <h2>
            {kind} compliance · {profile.status}
          </h2>
          <p>
            {profile.city_name} · Common compliance policy · version {profile.version}
          </p>
          <details>
            <summary>{profile.issues.length} checks remaining</summary>
            <ul>
              {profile.issues.map((i, n) => (
                <li key={n}>
                  {i.field}: {i.reason}
                </li>
              ))}
            </ul>
          </details>
          <h3>Information submitted for verification</h3>
          <dl>
            {profile.fields
              .filter((f) => f.kind !== "document" && profile.values[f.key])
              .map((f) => (
                <div
                  key={f.key}
                  style={{ padding: "8px 0", borderBottom: "1px solid #eee" }}
                >
                  <dt>
                    <strong>{f.label}</strong> · {f.basis} ·{" "}
                    {f.requirement_scope}
                  </dt>
                  <dd style={{ whiteSpace: "pre-wrap" }}>
                    {profile.values[f.key]}
                  </dd>
                </div>
              ))}
          </dl>
          <h3>Document evidence</h3>
          {kind === "restaurant" && (
            <p>
              <a
                href="https://foscos.fssai.gov.in/"
                target="_blank"
                rel="noreferrer"
              >
                Open official FoSCoS portal for FSSAI verification
              </a>
              . Record the result and reference in the document decision below.
            </p>
          )}
          <ul>
            {profile.documents.map((d) => (
              <li key={d.id} style={{ marginBottom: 12 }}>
                <strong>
                  {profile.fields.find((f) => f.key === d.field_key)?.label ??
                    d.field_key}
                </strong>{" "}
                · {d.status} ·{" "}
                {d.perpetual
                  ? "Perpetual"
                  : (d.expires_on ?? "Validity not specified")}
                <br />
                <a
                  href={`/api/backend/api/v1/compliance/documents/${d.id}/content`}
                  download={d.filename}
                >
                  Download private evidence: {d.filename}
                </a>{" "}
                <button
                  disabled={busy}
                  onClick={() => {
                    setDocument(d);
                    setReason("");
                    setVerification("");
                  }}
                >
                  Review document
                </button>
                {d.review_reason && <p>{d.review_reason}</p>}
              </li>
            ))}
          </ul>
          <h3>
            {document
              ? `Review: ${document.filename}`
              : "Final profile decision"}
          </h3>
          {document && (
            <>
              <label>
                Verification method
                <select
                  style={input}
                  value={method}
                  onChange={(e) => setMethod(e.target.value)}
                >
                  <option value="official_portal">
                    Official authority portal
                  </option>
                  <option value="issuer_confirmation">
                    Confirmation with issuer
                  </option>
                  <option value="manual_original_review">
                    Review of original evidence
                  </option>
                </select>
              </label>
              <label>
                Verification / issuer reference
                <input
                  style={input}
                  value={verification}
                  onChange={(e) => setVerification(e.target.value)}
                />
              </label>
            </>
          )}
          <label>
            Decision reason (do not copy sensitive document numbers here)
            <textarea
              style={input}
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          {document ? (
            <>
              <button
                disabled={busy || reason.length < 5 || !verification}
                onClick={() => run(() => decision("verified"))}
              >
                Verify document
              </button>{" "}
              <button
                disabled={busy || reason.length < 5}
                onClick={() => run(() => decision("rejected"))}
              >
                Reject document
              </button>{" "}
              <button onClick={() => setDocument(null)}>
                Profile decision
              </button>
            </>
          ) : (
            <>
              <button
                disabled={
                  busy || reason.length < 5 || profile.status !== "submitted"
                }
                onClick={() => run(() => decision("approved"))}
              >
                Approve compliance
              </button>{" "}
              <button
                disabled={busy || reason.length < 5}
                onClick={() => run(() => decision("changes_requested"))}
              >
                Request changes
              </button>
            </>
          )}
          <h3>Review history</h3>
          <ol>
            {profile.review_history?.map((r, i) => (
              <li key={i}>
                {r.created_at} · {r.action} · v{r.version}: {r.reason}
              </li>
            ))}
          </ol>
        </section>
      )}
      {busy && <p role="status">Saving or loading compliance records…</p>}
    </main>
  );
}
