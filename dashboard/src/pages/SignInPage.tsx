import { type SyntheticEvent, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { auth } from "../auth";
import { Header } from "../components/Header";

// Handlers sign in with the email and password their team set up. There is no
// sign-up: Supabase has it turned off.
export function SignInPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    setError(undefined);
    auth.signIn(email.trim(), password).then(
      () => {
        void navigate(from, { replace: true });
      },
      (reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Sign-in failed");
        setSending(false);
      },
    );
  }

  return (
    <>
      <Header />
      <main className="page sign-in-page">
        <section className="panel sign-in" aria-labelledby="sign-in-title">
          <h1 id="sign-in-title">Sign in</h1>
          <p className="muted">
            Sign in with your UnderCover email address to work the claims queue.
          </p>
          <form className="stacked-form" onSubmit={submit}>
            <label>
              Email address
              <input
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                }}
              />
            </label>
            <label>
              Password
              <input
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
            </label>
            <button type="submit" disabled={sending}>
              {sending ? "Signing in" : "Sign in"}
            </button>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
          </form>
        </section>
      </main>
    </>
  );
}
