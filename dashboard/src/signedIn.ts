import { createContext, useContext } from "react";
import type { SignedInHandler } from "./api";

// The signed-in handler, which RequireSignIn provides to every page.
export const SignedInContext = createContext<SignedInHandler | null>(null);

export function useSignedIn(): SignedInHandler {
  const signedIn = useContext(SignedInContext);
  if (!signedIn) throw new Error("useSignedIn needs RequireSignIn above it");
  return signedIn;
}
