import { useEffect, useState } from "react";
import { Navigate, Outlet, useLocation, useNavigate } from "react-router";
import { ApiError, type SignedInHandler, api } from "../api";
import { auth } from "../auth";
import { SignedInContext } from "../signedIn";
import { Header } from "./Header";
import { Message } from "./Message";

type State =
  | { kind: "checking" }
  | { kind: "signed_out" }
  | { kind: "signed_in"; signedIn: SignedInHandler }
  | { kind: "error"; error: Error };

// Every page needs a signed-in handler: anyone else is sent to sign in.
export function RequireSignIn() {
  const [state, setState] = useState<State>({ kind: "checking" });
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    const check = async (): Promise<State> => {
      if (!(await auth.accessToken())) return { kind: "signed_out" };
      try {
        return { kind: "signed_in", signedIn: await api.getSignedInHandler() };
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          await auth.signOut();
          return { kind: "signed_out" };
        }
        return {
          kind: "error",
          error: error instanceof Error ? error : new Error("Sign-in failed"),
        };
      }
    };
    void check().then((next) => {
      if (active) setState(next);
    });
    return () => {
      active = false;
    };
  }, []);

  if (state.kind === "signed_out")
    return (
      <Navigate to="/sign-in" replace state={{ from: location.pathname }} />
    );

  const signOut = () => {
    void auth.signOut().then(() => navigate("/sign-in"));
  };

  return (
    <>
      <Header
        signedIn={state.kind === "signed_in" ? state.signedIn : undefined}
        onSignOut={signOut}
      />
      <main className="page">
        {state.kind === "signed_in" ? (
          <SignedInContext value={state.signedIn}>
            <Outlet />
          </SignedInContext>
        ) : (
          <section className="panel">
            <Message error={state.kind === "error" ? state.error : undefined} />
          </section>
        )}
      </main>
    </>
  );
}
