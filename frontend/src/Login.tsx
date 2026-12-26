import { useState, type FormEvent } from "react";
import { api } from "./api";
import type { Profile } from "./types";
import { Field, Problem, useAction } from "./ui";

export function Login({ onSignedIn }: { onSignedIn: (profile: Profile) => void }) {
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api("auth/csrf");
      onSignedIn(await api<Profile>("auth/login", { login_id: loginId, password }));
    });
  };
  return (
    <main className="narrow">
      <h1>Sign in</h1>
      <form className="card" onSubmit={submit}>
        <Field label="Login ID">
          <input value={loginId} onChange={(e) => setLoginId(e.target.value)} autoComplete="username"
                 autoCapitalize="none" required />
        </Field>
        <Field label="Password">
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                 autoComplete="current-password" required />
        </Field>
        <Problem text={error} />
        <button disabled={busy}>Sign in</button>
      </form>
      <p className="hint">Forgot your password? Ask HR to reset it.</p>
    </main>
  );
}

export function ChangePassword(props: { onChanged: (profile: Profile) => void; onSignOut: () => void }) {
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const { busy, error, run } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      if (next !== again) throw new Error("The two new passwords are not the same.");
      props.onChanged(await api<Profile>("auth/password", { old_password: old, new_password: next }));
    });
  };
  return (
    <main className="narrow">
      <h1>Set your own password</h1>
      <p className="hint">You signed in with a temporary password. Replace it to continue.</p>
      <form className="card" onSubmit={submit}>
        <Field label="Temporary password">
          <input type="password" value={old} onChange={(e) => setOld(e.target.value)} autoComplete="current-password" required />
        </Field>
        <Field label="New password (8 characters or more)">
          <input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" required />
        </Field>
        <Field label="New password again">
          <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" required />
        </Field>
        <Problem text={error} />
        <button disabled={busy}>Save password</button>
        <button type="button" className="secondary" onClick={props.onSignOut}>Sign out</button>
      </form>
    </main>
  );
}
