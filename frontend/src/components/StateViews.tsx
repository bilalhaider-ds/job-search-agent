import { AlertCircle, Bookmark, Inbox, RefreshCw, RotateCcw } from 'lucide-react';
import { Button } from './ui/Button';
import { Card } from './ui/Card';

export function LoadingState() {
  return (
    <div role="status" aria-live="polite" className="space-y-[var(--space-4)]">
      <Card className="px-[var(--space-5)] py-[var(--space-3)]">
        <p className="text-[length:var(--type-body)] font-medium text-[var(--color-text-primary)]">
          Searching Pakistan &amp; remote listings...
        </p>
      </Card>

      <div className="grid grid-cols-1 gap-[var(--space-4)] md:grid-cols-2 xl:grid-cols-3">
        {[1, 2, 3, 4, 5, 6].map((item) => (
          <Card
            key={item}
            className="flex min-h-[224px] animate-pulse flex-col justify-between p-[var(--space-5)]"
          >
            <div className="flex items-center justify-between">
              <div className="h-10 w-10 rounded-[var(--radius-pill)] bg-[var(--color-surface-subtle)]" />
              <div className="h-6 w-16 rounded-[var(--radius-pill)] bg-[var(--color-surface-subtle)]" />
            </div>
            <div className="space-y-[var(--space-2)]">
              <div className="h-3 w-1/3 rounded bg-[var(--color-surface-subtle)]" />
              <div className="h-4 w-4/5 rounded bg-[var(--color-surface-subtle)]" />
              <div className="h-3 w-1/2 rounded bg-[var(--color-surface-subtle)]" />
            </div>
            <div className="flex items-center justify-between border-t border-[var(--color-border-subtle)] pt-[var(--space-3)]">
              <div className="h-3 w-24 rounded bg-[var(--color-surface-subtle)]" />
              <div className="h-7 w-20 rounded-[var(--radius-pill)] bg-[var(--color-surface-subtle)]" />
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}

interface ErrorStateProps {
  message: string;
  onRetry: () => void;
}

export function ErrorState({ message, onRetry }: ErrorStateProps) {
  return (
    <Card
      as="div"
      role="alert"
      className="flex flex-col items-start justify-between gap-[var(--space-4)] border-[var(--color-status-danger-border)] p-[var(--space-6)] sm:flex-row sm:items-center"
    >
      <div className="flex items-start gap-[var(--space-3)]">
        <AlertCircle
          className="mt-0.5 h-5 w-5 shrink-0 text-[var(--color-status-danger)]"
          aria-hidden="true"
        />
        <div>
          <h3 className="text-[length:var(--type-title)] font-bold text-[var(--color-text-primary)]">
            Search request failed
          </h3>
          <p className="mt-[var(--space-1)] text-[length:var(--type-body)] text-[var(--color-text-muted)]">
            {message}
          </p>
        </div>
      </div>

      <Button variant="danger" onClick={onRetry}>
        <RefreshCw className="h-4 w-4" aria-hidden="true" />
        <span>Retry</span>
      </Button>
    </Card>
  );
}

interface EmptyStateProps {
  mode: 'saved' | 'no_results';
  tabLabel: string;
  hasActiveRefinements: boolean;
  onClearRefinements: () => void;
  onResetSearch: () => void;
}

export function EmptyState({
  mode,
  tabLabel,
  hasActiveRefinements,
  onClearRefinements,
  onResetSearch,
}: EmptyStateProps) {
  return (
    <Card className="flex flex-col items-center justify-center px-[var(--space-6)] py-[var(--space-8)] text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-[var(--radius-pill)] bg-[var(--color-surface-subtle)] text-[var(--color-text-muted)]">
        {mode === 'saved' ? (
          <Bookmark className="h-5 w-5" aria-hidden="true" />
        ) : (
          <Inbox className="h-5 w-5" aria-hidden="true" />
        )}
      </div>

      <h3 className="mt-[var(--space-4)] text-[length:var(--type-title)] font-bold text-[var(--color-text-primary)]">
        {mode === 'saved' ? 'No saved jobs yet' : `No matching jobs in ${tabLabel}`}
      </h3>
      <p className="mt-[var(--space-2)] max-w-md text-[length:var(--type-body)] text-[var(--color-text-muted)]">
        {mode === 'saved'
          ? 'Click the bookmark icon on any listing to keep it in your local Saved list.'
          : 'Try widening the recency window, removing job type filters, or clearing refinements.'}
      </p>

      {mode === 'no_results' && (
        <div className="mt-[var(--space-5)] flex flex-wrap justify-center gap-[var(--space-2)]">
          {hasActiveRefinements && (
            <Button variant="quiet" onClick={onClearRefinements}>
              Clear Refinements
            </Button>
          )}
          <Button variant="primary" onClick={onResetSearch}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            <span>Reset Search</span>
          </Button>
        </div>
      )}
    </Card>
  );
}
