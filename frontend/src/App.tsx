import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { Approvals } from "./Approvals";
import { ChangePassword, Login } from "./Login";
import { MyLeave } from "./MyLeave";
import type { Profile } from "./types";
import { Problem } from "./ui";

export function App() {
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined); // undefined: still checking
  const [tab, setTab] = useState<"leave" | "approvals">("leave");
  const [offline, setOffline] = useState("");

  useEffect(() => {
    api("auth/csrf")
      .then(() => api<Profile>("auth/me"))
      .then(setProfile)
      .catch((problem: ApiError) => {
        if (problem.status === 403) setProfile(null);
        else setOffline(problem.message);
      });
  }, []);

  const setPending = useCallback((n: number) =>
    setProfile((p) => (p ? { ...p, pending_approvals: n } : p)), []);

  const signOut = async () => {
    await api("auth/logout", {}).catch(() => undefined);
    setTab("leave");
    setProfile(null);
  };

  if (offline) return <main className="narrow"><Problem text={offline} /></main>;
  if (profile === undefined) return <main className="narrow"><p className="hint">Loading…</p></main>;
  if (profile === null) return <Login onSignedIn={setProfile} />;
  if (profile.must_change_password) return <ChangePassword onChanged={setProfile} onSignOut={signOut} />;

  const shown = profile.is_employee ? tab : "approvals";
  return (
    <main>
      <header className="row spread top">
        <div><strong>{profile.name}</strong><div className="hint">{profile.client}</div></div>
        <button className="secondary" onClick={signOut}>Sign out</button>
      </header>
      <nav>
        {profile.is_employee && (
          <button aria-current={shown === "leave"} onClick={() => setTab("leave")}>My leave</button>
        )}
        <button aria-current={shown === "approvals"} onClick={() => setTab("approvals")}>
          Approvals{profile.pending_approvals > 0 && <span className="count">{profile.pending_approvals}</span>}
        </button>
      </nav>
      {shown === "leave" ? <MyLeave /> : <Approvals onCount={setPending} />}
    </main>
  );
}
