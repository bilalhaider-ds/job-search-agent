import type { ReactNode } from 'react';

const QUICK_LAUNCH_ROLES = [
  'Python Developer',
  'Data Scientist',
  'DevOps Engineer',
  'Full-Stack Engineer',
  'Cybersecurity',
];

interface LaunchpadProps {
  searchBar: ReactNode;
  isQuotaExhausted: boolean;
  onQuickLaunch: (role: string) => void;
}

export function Launchpad({
  searchBar,
  isQuotaExhausted,
  onQuickLaunch,
}: LaunchpadProps) {
  return (
    <section
      aria-label="Search launchpad"
      className="mx-auto flex w-full max-w-5xl flex-col items-center py-[var(--space-8)] text-center sm:py-16"
    >
      <p className="mb-[var(--space-2)] text-[length:var(--type-meta)] font-medium tracking-wide text-[var(--color-text-muted)] uppercase">
        Local tech. Global remote.
      </p>

      <h1 className="max-w-2xl text-[length:var(--type-display)] leading-tight font-bold tracking-tight text-[var(--color-text-primary)] sm:text-4xl">
        Find verified tech roles in Pakistan &amp; remote
      </h1>

      <p className="mt-[var(--space-3)] max-w-xl text-[length:var(--type-body)] text-[var(--color-text-muted)]">
        Search live on-site and hybrid roles across Pakistan alongside worldwide remote opportunities.
      </p>

      <div className="mt-[var(--space-6)] w-full text-left">{searchBar}</div>

      <div className="mt-[var(--space-5)] flex flex-wrap items-center justify-center gap-[var(--space-2)]">
        <span className="text-[length:var(--type-meta)] font-medium text-[var(--color-text-muted)]">
          Popular roles:
        </span>
        {QUICK_LAUNCH_ROLES.map((role) => (
          <button
            key={role}
            type="button"
            disabled={isQuotaExhausted}
            title={
              isQuotaExhausted
                ? 'Daily search limit reached — resets at 00:00 UTC'
                : undefined
            }
            onClick={() => onQuickLaunch(role)}
            className="rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] px-[var(--space-3)] py-1.5 text-[length:var(--type-meta)] font-medium text-[var(--color-text-primary)] shadow-[var(--shadow-card)] transition-opacity duration-150 hover:border-[var(--color-border-strong)] hover:bg-[var(--color-surface-subtle)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-surface-canvas)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {role}
          </button>
        ))}
      </div>
    </section>
  );
}
