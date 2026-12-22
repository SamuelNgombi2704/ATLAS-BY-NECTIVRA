import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";

export function AtlasLogo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="atlas-logo" aria-label="Nectivra Atlas">
      <span className="atlas-logo-mark" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      {!compact && (
        <span className="atlas-logo-name">
          <strong>NECTIVRA</strong>
          <small>ATLAS</small>
        </span>
      )}
    </div>
  );
}

export function Button({
  variant = "primary",
  children,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
}) {
  return (
    <button
      className={`atlas-button atlas-button-${variant} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <label className="atlas-field">
      <span className="atlas-field-label">{label}</span>
      {children}
      {error ? (
        <span className="atlas-field-error">{error}</span>
      ) : hint ? (
        <span className="atlas-field-hint">{hint}</span>
      ) : null}
    </label>
  );
}

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input className="atlas-input" {...props} />;
}

export function PageHeader({
  eyebrow,
  title,
  subtitle,
  actions,
}: {
  eyebrow?: string;
  title: string;
  subtitle?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="atlas-page-header">
      <div>
        {eyebrow && <p className="atlas-eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {subtitle && <p className="atlas-page-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="atlas-page-actions">{actions}</div>}
    </header>
  );
}
