import { useState, type FormEvent } from "react";
import { api } from "./api";
import { count } from "./format";
import type { Leave, LeaveType } from "./types";
import { Field, Problem, useAction } from "./ui";

/** Files new leave, or sends a returned request again (then `existing` is set). */
export function LeaveForm(props: { types: LeaveType[]; existing?: Leave; onDone: () => Promise<void>; onClose: () => void }) {
  const { existing, types } = props;
  const [typeId, setTypeId] = useState(existing?.type_id ?? types[0]?.id);
  const [start, setStart] = useState(existing?.start ?? "");
  const [end, setEnd] = useState(existing?.end ?? "");
  const [firstHalf, setFirstHalf] = useState(existing?.half_days.includes(existing.start) ?? false);
  const [lastHalf, setLastHalf] = useState(
    existing ? existing.start !== existing.end && existing.half_days.includes(existing.end) : false);
  const [reason, setReason] = useState(existing?.reason ?? "");
  const { busy, error, run } = useAction();
  const type = types.find((t) => t.id === typeId);
  const oneDay = start !== "" && start === end;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const half_days: string[] = [];
    if (type?.half_day_allowed !== false) {
      if (firstHalf) half_days.push(start);
      if (lastHalf && !oneDay) half_days.push(end);
    }
    const body = { start, end, half_days, reason };
    void run(async () => {
      if (existing) await api(`leave/requests/${existing.id}/resubmit`, body);
      else await api("leave/requests", { ...body, type: typeId });
      await props.onDone();
    });
  };

  return (
    <form className="card" onSubmit={submit}>
      <h2>{existing ? `Change and send again: ${existing.type}` : "File leave"}</h2>
      {!existing && (
        <Field label="Type">
          <select value={typeId} onChange={(e) => setTypeId(Number(e.target.value))}>
            {types.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </Field>
      )}
      {type?.limit && <p className="hint">{type.limit}.</p>}
      {type?.balances.map((b) => <p className="hint" key={b.year}>Credits for {b.year}: {count(b.available)}.</p>)}
      {type?.requires_document && <p className="hint">Your approver will ask to see a supporting document.</p>}
      <div className="pair">
        <Field label="First day">
          <input type="date" value={start} required
                 onChange={(e) => { setStart(e.target.value); if (!end || end < e.target.value) setEnd(e.target.value); }} />
        </Field>
        <Field label="Last day">
          <input type="date" value={end} min={start} required onChange={(e) => setEnd(e.target.value)} />
        </Field>
      </div>
      {type?.half_day_allowed !== false && (
        <div className="checks">
          <label><input type="checkbox" checked={firstHalf} onChange={(e) => setFirstHalf(e.target.checked)} />
            {oneDay ? "Half day only" : "First day is a half day"}</label>
          {!oneDay && (
            <label><input type="checkbox" checked={lastHalf} onChange={(e) => setLastHalf(e.target.checked)} />
              Last day is a half day</label>
          )}
        </div>
      )}
      <Field label="Reason">
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />
      </Field>
      <Problem text={error} />
      <div className="row">
        <button disabled={busy}>{existing ? "Send again" : "Send for approval"}</button>
        <button type="button" className="secondary" onClick={props.onClose}>Close</button>
      </div>
    </form>
  );
}
