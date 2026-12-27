import type { ReactNode } from "react";
import { Link } from "react-router";

// Every page opens the same way: where it sits, its title, one line on what
// it is for, and any labels or action that belong with the title.
export function PageHeader({
  title,
  description,
  eyebrow,
  back,
  children,
}: Readonly<{
  title: ReactNode;
  description?: ReactNode;
  eyebrow?: ReactNode;
  back?: { to: string; label: string };
  children?: ReactNode;
}>) {
  return (
    <header className="page-header">
      {back && (
        <p className="page-back">
          <Link to={back.to}>← {back.label}</Link>
        </p>
      )}
      {eyebrow && <p className="page-eyebrow mono muted">{eyebrow}</p>}
      <div className="page-title">
        <h1>{title}</h1>
        {children}
      </div>
      {description && <p className="lead">{description}</p>}
    </header>
  );
}
