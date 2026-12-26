import { useState, type FormEvent, type ReactNode } from "react";

/** Runs one action at a time and keeps its error message next to the button. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export const Problem = ({ text }: { text: string }) =>
  text ? <p className="problem" role="alert">{text}</p> : null;

export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <label className="field"><span>{label}</span>{children}</label>
);

export const Badge = ({ status }: { status: string }) => <span className={`badge ${status}`}>{status}</span>;

/** A button that asks for a reason (or a yes) before it does anything. */
export function Confirmed(props: {
  label: string; confirm: string; needsReason?: boolean; danger?: boolean;
  action: (reason: string) => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const { busy, error, run } = useAction();

  if (!open) return <button className="secondary" onClick={() => setOpen(true)}>{props.label}</button>;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(() => props.action(reason));
  };
  return (
    <form className="confirm" onSubmit={submit}>
      {props.needsReason && (
        <Field label="Reason">
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} required maxLength={1000} autoFocus />
        </Field>
      )}
      <Problem text={error} />
      <div className="row">
        <button className={props.danger ? "danger" : ""} disabled={busy}>{props.confirm}</button>
        <button type="button" className="secondary" onClick={() => setOpen(false)}>Back</button>
      </div>
    </form>
  );
}
