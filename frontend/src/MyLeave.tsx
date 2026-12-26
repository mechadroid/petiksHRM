import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { count, span, when } from "./format";
import { LeaveForm } from "./LeaveForm";
import type { HistoryLine, Leave, LeaveType } from "./types";
import { Badge, Confirmed, Problem, useAction } from "./ui";

const ACTIONS: Record<string, string> = {
  submitted: "Sent", approve: "Approved", reject: "Rejected", return: "Returned", resubmitted: "Sent again",
  cancelled: "Cancelled", appealed: "Appealed", appealed_in_person: "Appealed in person",
  overridden: "Approved on appeal", appeal_denied: "Appeal denied", skipped: "Level skipped",
  timed_out: "No action in time", no_approver: "No approver available",
};

const History = ({ lines }: { lines: HistoryLine[] }) => (
  <ul className="history">
    {lines.map((line, i) => (
      <li key={i}>
        <strong>{ACTIONS[line.action] ?? line.action}</strong> by {line.by}, {when(line.at)}
        {line.reason && <div className="quote">{line.reason}</div>}
      </li>
    ))}
  </ul>
);

function LeaveCard({ item, types, reload }: { item: Leave; types: LeaveType[]; reload: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const cancellation = item.cancellation;
  const openCancel = cancellation && ["pending", "returned"].includes(cancellation.status);
  const send = (path: string) => async (reason: string) => {
    await api(`leave/requests/${item.id}/${path}`, { reason });
    await reload();
  };

  if (editing) {
    return <LeaveForm types={types} existing={item} onClose={() => setEditing(false)}
                      onDone={async () => { setEditing(false); await reload(); }} />;
  }
  return (
    <article className="card">
      <header className="row spread">
        <strong>{item.type}</strong>
        <Badge status={item.status} />
      </header>
      <p>{span(item.start, item.end)} · {count(item.days)}</p>
      {item.reason && <p className="quote">{item.reason}</p>}
      {item.waiting_on.length > 0 && <p className="hint">Waiting for {item.waiting_on.join(", ")}.</p>}
      {item.appeal_waiting && <p className="hint">Your appeal is with HR.</p>}
      {openCancel && (
        <p className="hint">
          {cancellation.status === "returned"
            ? "Your cancellation request was returned. See below, then withdraw it to ask again."
            : `Cancellation waiting for ${cancellation.waiting_on.join(", ") || "HR"}. The leave stays approved until then.`}
        </p>
      )}
      {cancellation?.status === "rejected" && <p className="hint">Your cancellation request was refused.</p>}
      <details>
        <summary>History</summary>
        <History lines={item.history} />
        {cancellation && (<><p className="hint">Cancellation: {cancellation.reason}</p><History lines={cancellation.history} /></>)}
      </details>
      <div className="actions">
        {item.can_resubmit && <button onClick={() => setEditing(true)}>Change and send again</button>}
        {item.can_cancel && <Confirmed label="Cancel request" confirm="Yes, cancel it" danger action={send("cancel")} />}
        {item.can_request_cancel && (
          <Confirmed label="Ask to cancel" confirm="Send to supervisor" needsReason action={send("request-cancellation")} />
        )}
        {openCancel && <Confirmed label="Withdraw cancellation" confirm="Yes, keep my leave" action={send("withdraw-cancellation")} />}
        {item.can_appeal && item.appeal_deadline && (
          <>
            <Confirmed label="Appeal" confirm="Send appeal to HR" needsReason action={send("appeal")} />
            <p className="hint">Appeal by {when(item.appeal_deadline)}.</p>
          </>
        )}
      </div>
    </article>
  );
}

export function MyLeave() {
  const [types, setTypes] = useState<LeaveType[]>([]);
  const [items, setItems] = useState<Leave[] | null>(null);
  const [filing, setFiling] = useState(false);
  const { error, run } = useAction();

  const load = useCallback(async () => {
    const [nextTypes, nextItems] = await Promise.all([api<LeaveType[]>("leave/types"), api<Leave[]>("leave/requests")]);
    setTypes(nextTypes);
    setItems(nextItems);
  }, []);
  const reload = () => run(load);
  useEffect(() => { void run(load); }, [load]);

  const credits = types.filter((t) => t.balances.some((b) => b.available !== 0));
  return (
    <>
      <Problem text={error} />
      {credits.length > 0 && (
        <section className="balances">
          {credits.map((t) => t.balances.filter((b) => b.available !== 0).map((b) => (
            <div className="tile" key={`${t.id}-${b.year}`}>
              <b>{b.available}</b><span>{t.name}, {b.year}</span>
            </div>
          )))}
        </section>
      )}
      {filing ? (
        <LeaveForm types={types} onClose={() => setFiling(false)}
                   onDone={async () => { setFiling(false); await reload(); }} />
      ) : (
        <button onClick={() => setFiling(true)} disabled={types.length === 0}>File leave</button>
      )}
      <h2>My requests</h2>
      {items === null ? !error && <p className="hint">Loading…</p>
        : items.length === 0 ? <p className="hint">Nothing filed yet.</p>
        : items.map((item) => <LeaveCard key={item.id} item={item} types={types} reload={reload} />)}
    </>
  );
}
