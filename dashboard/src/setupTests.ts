// Every test starts signed in, with no call to Supabase Auth.
import { beforeEach, vi } from "vitest";
import { auth } from "./auth";

beforeEach(() => {
  vi.spyOn(auth, "accessToken").mockResolvedValue("test-token");
  vi.spyOn(auth, "signIn").mockResolvedValue();
  vi.spyOn(auth, "signOut").mockResolvedValue();
});
