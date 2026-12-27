import { Route, Routes } from "react-router";
import { RequireSignIn } from "./components/RequireSignIn";
import { ClaimPage } from "./pages/ClaimPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { InstructionsPage } from "./pages/InstructionsPage";
import { QueuePage } from "./pages/QueuePage";
import { ScoreboardPage } from "./pages/ScoreboardPage";
import { SignInPage } from "./pages/SignInPage";

export function App() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route element={<RequireSignIn />}>
        <Route path="/" element={<QueuePage />} />
        <Route path="/claims/:claimId" element={<ClaimPage />} />
        <Route path="/scoreboard" element={<ScoreboardPage />} />
        <Route path="/scoreboard/:runId" element={<EvaluationPage />} />
        <Route path="/instructions" element={<InstructionsPage />} />
        <Route path="*" element={<p className="message">Page not found</p>} />
      </Route>
    </Routes>
  );
}
