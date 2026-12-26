import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { count, day, span, when } from "./format";
import type { Task } from "./types";
import { Confirmed, Problem, useAction } from "./ui";

export function Approvals({ onCount }: { onCount: (n: number) => void }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const { error, run } = useAction();

  const load = useCallback(async () => {
    const next = await api<Task[]>("approvals/inbox");
    setTasks(next);
    onCount(next.length);
  }, [onCount]);
  useEffect(() => { void run(load); }, [load]);

  const decide = (task: Task, decision: string) => async (reason: string) => {
    await api(`approvals/${task.id}/decide`, { decision, reason });
    await run(load);
  };

  return (
    <>
      <h2>Waiting for you</h2>
      <Problem text={error} />
      {tasks === null ? !error && <p className="hint">Loading…</p>
        : tasks.length === 0 ? <p className="hint">Nothing to approve.</p>
        : tasks.map((task) => (
          <article className="card" key={task.id}>
            <header><strong>{task.requester}</strong> <span className="hint">{task.employee_number}</span></header>
            <p><strong>{task.title}</strong></p>
            {task.start && task.end && <p>{span(task.start, task.end)} · {count(task.days ?? 0)}</p>}
            {task.half_days && task.half_days.length > 0 && <p className="hint">Half day: {task.half_days.map(day).join(", ")}</p>}
            {task.reason && <p className="quote">{task.reason}</p>}
            {task.note && <p className="hint">{task.note}</p>}
            {task.due_at && <p className="hint">Decide by {when(task.due_at)}.</p>}
            <div className="actions">
              <Confirmed label="Approve" confirm="Confirm approval" action={decide(task, "approve")} />
              <Confirmed label="Reject" confirm="Confirm rejection" needsReason danger action={decide(task, "reject")} />
              {task.type === "leave" && (
                <Confirmed label="Return for changes" confirm="Send back" needsReason action={decide(task, "return")} />
              )}
            </div>
          </article>
        ))}
    </>
  );
}
