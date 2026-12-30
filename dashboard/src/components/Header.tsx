import { Link, NavLink } from "react-router";
import type { SignedInHandler } from "../api";

export function Header({
  signedIn,
  onSignOut,
}: Readonly<{ signedIn?: SignedInHandler; onSignOut?: () => void }>) {
  return (
    <header className="header">
      <Link to="/" className="brand">
        UnderCover <span className="tagline">claims platform</span>
      </Link>
      {signedIn && (
        <>
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>
              Queue
            </NavLink>
            <NavLink to="/scoreboard">Scoreboard</NavLink>
            <NavLink to="/improvement">Improvement</NavLink>
            <NavLink to="/configuration">Configuration</NavLink>
            <NavLink to="/settings">Settings</NavLink>
          </nav>
          <div className="signed-in">
            <span>
              <span className="signed-in-name">{signedIn.handler.name}</span>
              <span className="muted"> · {signedIn.handler.role}</span>
            </span>
            <button type="button" className="secondary" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        </>
      )}
    </header>
  );
}
