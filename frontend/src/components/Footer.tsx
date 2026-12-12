import { Lock } from 'lucide-react';

function GitHubIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      className="h-4 w-4"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0 1 12 6.844a9.59 9.59 0 0 1 2.504.337c1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0 0 22 12.017C22 6.484 17.522 2 12 2Z"
      />
    </svg>
  );
}

function LinkedInIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      className="h-4 w-4"
      aria-hidden="true"
    >
      <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77Z" />
    </svg>
  );
}

interface FooterProps {
  isOwnerUnlimited: boolean;
  onOpenOwnerUnlock: () => void;
  onOwnerLogout: () => void;
}

export function Footer({
  isOwnerUnlimited,
  onOpenOwnerUnlock,
  onOwnerLogout,
}: FooterProps) {
  return (
    <footer className="mt-[var(--space-8)] border-t border-[var(--color-border-subtle)] bg-[var(--color-surface-card)]">
      <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-[var(--space-3)] px-[var(--space-4)] py-[var(--space-5)] text-[length:var(--type-meta)] text-[var(--color-text-muted)] sm:flex-row sm:px-[var(--space-6)] lg:px-[var(--space-8)]">
        <p>
          <span className="font-bold text-[var(--color-text-primary)]">RoleBridge</span>
          <span className="hidden sm:inline">
            <span className="mx-2 opacity-40">·</span>
            <span>Local tech. Global remote.</span>
          </span>
          <span className="mx-2 opacity-40">·</span>
          <span>
            Made by{' '}
            <span className="font-semibold text-[var(--color-text-primary)]">
              BilalHaider
            </span>
          </span>
        </p>

        <nav aria-label="Bilal Haider social profiles and owner access" className="flex flex-wrap items-center justify-center gap-[var(--space-2)]">
          <a
            href="https://github.com/bilalhaider-ds"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="GitHub profile for bilalhaider-ds (opens in a new tab)"
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] px-[var(--space-3)] py-1.5 text-[length:var(--type-meta)] font-medium text-[var(--color-text-primary)] transition-opacity duration-150 hover:border-[var(--color-border-strong)] hover:opacity-85 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2"
          >
            <GitHubIcon />
            <span>GitHub</span>
          </a>

          <a
            href="https://www.linkedin.com/in/bilalhaider-ds"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="LinkedIn profile for bilalhaider-ds (opens in a new tab)"
            className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] px-[var(--space-3)] py-1.5 text-[length:var(--type-meta)] font-medium text-[var(--color-text-primary)] transition-opacity duration-150 hover:border-[var(--color-border-strong)] hover:opacity-85 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2"
          >
            <LinkedInIcon />
            <span>LinkedIn</span>
          </a>

          <button
            type="button"
            onClick={isOwnerUnlimited ? onOwnerLogout : onOpenOwnerUnlock}
            aria-label={isOwnerUnlimited ? 'Sign out of owner mode' : 'Owner unlock'}
            title={isOwnerUnlimited ? 'Sign out of owner mode' : 'Owner unlock'}
            className="inline-flex items-center gap-1 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] px-[var(--space-2)] py-1.5 text-[length:var(--type-meta)] text-[var(--color-text-muted)] transition-opacity duration-150 hover:border-[var(--color-border-strong)] hover:text-[var(--color-text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2"
          >
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isOwnerUnlimited ? 'Lock' : 'Owner'}</span>
          </button>
        </nav>
      </div>
    </footer>
  );
}
