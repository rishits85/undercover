// The dashboard's only Supabase client: handlers sign in with their email and
// password through Supabase Auth, and the backend checks the session's access
// token on every action. The address and the publishable key are public.
import { createClient } from "@supabase/supabase-js";

const supabase = createClient(
  import.meta.env.VITE_SUPABASE_URL,
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY,
);

export const auth = {
  signIn: async (email: string, password: string): Promise<void> => {
    const { error } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (error) throw new Error(error.message);
  },
  signOut: async (): Promise<void> => {
    await supabase.auth.signOut();
  },
  // The session's access token, refreshed when it has expired, or undefined.
  accessToken: async (): Promise<string | undefined> => {
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token;
  },
};
