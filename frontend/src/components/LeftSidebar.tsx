import { motion, useReducedMotion } from 'framer-motion';
import { AlertCircle, Check, X } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import type { JobTypeOption, LocationMode } from '../types/job';
import { Button } from './ui/Button';
import { Card } from './ui/Card';

const SIDEBAR_JOB_TYPES: { value: JobTypeOption; label: string }[] = [
  { value: 'FULLTIME', label: 'Full-time' },
  { value: 'CONTRACTOR', label: 'Contract' },
  { value: 'PARTTIME', label: 'Part-time' },
  { value: 'INTERN', label: 'Intern' },
];

interface LeftSidebarProps {
  hasSearched: boolean;
  isRefining: boolean;
  locationMode: LocationMode;
  selectedJobTypes: JobTypeOption[];
  appliedRefinements: string[];
  onLocationModeChange: (mode: LocationMode) => void;
  onToggleJobType: (jobType: JobTypeOption) => void;
  onApplyRefinement: (instruction: string) => Promise<boolean>;
  onResetRefinements: () => void;
  onResetFilters: () => void;
}

export function LeftSidebar({
  hasSearched,
  isRefining,
  locationMode,
  selectedJobTypes,
  appliedRefinements,
  onLocationModeChange,
  onToggleJobType,
  onApplyRefinement,
  onResetRefinements,
  onResetFilters,
}: LeftSidebarProps) {
  const prefersReducedMotion = useReducedMotion();
  const [refinementInput, setRefinementInput] = useState('');
  const [refinementError, setRefinementError] = useState<string | null>(null);

  async function handleRefineSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!hasSearched) {
      setRefinementError('Run a search first before refining results.');
      return;
    }
    if (!refinementInput.trim()) {
      setRefinementError('Enter a refinement instruction first.');
      return;
    }
    setRefinementError(null);
    const ok = await onApplyRefinement(refinementInput);
    if (ok) {
      setRefinementInput('');
    }
  }

  return (
    <aside
      aria-label="Search refinement and filters"
      className="grid w-full shrink-0 grid-cols-1 gap-[var(--space-4)] md:grid-cols-2 lg:sticky lg:top-[var(--space-5)] lg:w-[272px] lg:grid-cols-1"
    >
      <Card as="section" className="p-[var(--space-5)]">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-[length:var(--type-title)] font-bold text-[var(--color-text-primary)]">
            Filters
          </h2>
          <Button
            variant="quiet"
            onClick={onResetFilters}
            className="px-[var(--space-2)] py-1 text-[length:var(--type-meta)]"
          >
            Reset Filters
          </Button>
        </div>

        <div className="mt-[var(--space-4)] space-y-[var(--space-4)]">
          <div>
            <p className="mb-[var(--space-2)] text-[length:var(--type-meta)] font-semibold text-[var(--color-text-muted)] uppercase">
              Location Mode
            </p>
            <div
              role="group"
              aria-label="Location mode"
              className="grid grid-cols-2 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] p-[var(--space-1)]"
            >
              <button
                type="button"
                aria-pressed={locationMode === 'dual'}
                onClick={() => onLocationModeChange('dual')}
                className={`relative rounded-[var(--radius-pill)] px-[var(--space-2)] py-[var(--space-1)] text-[length:var(--type-meta)] font-semibold transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                  locationMode === 'dual'
                    ? 'text-[var(--color-accent-text)]'
                    : 'text-[var(--color-text-muted)] hover:text-[var(--color-text-primary)]'
                }`}
              >
                {locationMode === 'dual' && (
                  <motion.span
                    layoutId="location-mode-pill"
                    transition={{
                      duration: prefersReducedMotion ? 0.01 : 0.18,
                      ease: [0.16, 1, 0.3, 1],
                    }}
                    className="absolute inset-0 rounded-[var(--radius-pill)] bg-[var(--color-accent)]"
                  />
                )}
                <span className="relative z-10">PK + Remote</span>
              </button>
              <button
                type="button"
                aria-pressed={locationMode === 'remote_only'}
                onClick={() => onLocationModeChange('remote_only')}
                className={`relative rounded-[var(--radius-pill)] px-[var(--space-2)] py-[var(--space-1)] text-[length:var(--type-meta)] font-semibold transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                  locationMode === 'remote_only'
                    ? 'text-[var(--color-accent-text)]'
                    : 'text-[var(--color-text-muted)] hover:text-[var(--color-text-primary)]'
                }`}
              >
                {locationMode === 'remote_only' && (
                  <motion.span
                    layoutId="location-mode-pill"
                    transition={{
                      duration: prefersReducedMotion ? 0.01 : 0.18,
                      ease: [0.16, 1, 0.3, 1],
                    }}
                    className="absolute inset-0 rounded-[var(--radius-pill)] bg-[var(--color-accent)]"
                  />
                )}
                <span className="relative z-10">Remote Only</span>
              </button>
            </div>
          </div>

          <div>
            <p className="mb-[var(--space-2)] text-[length:var(--type-meta)] font-semibold text-[var(--color-text-muted)] uppercase">
              Job Type
            </p>
            <div role="group" aria-label="Job type filters" className="flex flex-wrap gap-1.5">
              {SIDEBAR_JOB_TYPES.map((item) => {
                const isActive = selectedJobTypes.includes(item.value);
                return (
                  <button
                    key={item.value}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => onToggleJobType(item.value)}
                    className={`inline-flex items-center gap-1 rounded-[var(--radius-pill)] border px-[var(--space-3)] py-1 text-[length:var(--type-meta)] font-medium transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                      isActive
                        ? 'border-[var(--color-accent)] bg-[var(--color-accent)] text-[var(--color-accent-text)]'
                        : 'border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)] hover:border-[var(--color-border-strong)]'
                    }`}
                  >
                    {isActive && <Check className="h-3 w-3" aria-hidden="true" />}
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </Card>

      <Card as="section" className="p-[var(--space-5)]">
        <h2 className="text-[length:var(--type-title)] font-bold text-[var(--color-text-primary)]">
          Refine Results
        </h2>
        <p className="mt-[var(--space-1)] text-[length:var(--type-meta)] leading-relaxed text-[var(--color-text-muted)]">
          Filter active listings in plain text without re-running external search
        </p>

        <form onSubmit={handleRefineSubmit} noValidate className="mt-[var(--space-3)] space-y-[var(--space-3)]">
          <div>
            <label htmlFor="sidebar-refine-input" className="sr-only">
              Refinement filter instruction
            </label>
            <textarea
              id="sidebar-refine-input"
              rows={3}
              value={refinementInput}
              onChange={(e) => {
                setRefinementInput(e.target.value);
                if (refinementError) setRefinementError(null);
              }}
              placeholder="e.g., Lahore only, no internships"
              aria-invalid={Boolean(refinementError)}
              aria-describedby={refinementError ? 'sidebar-refine-error' : undefined}
              className={`w-full resize-none rounded-[var(--radius-md)] border bg-[var(--color-surface-subtle)] p-[var(--space-3)] text-base sm:text-[length:var(--type-body)] text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] focus-visible:bg-[var(--color-surface-card)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                refinementError
                  ? 'border-[var(--color-status-danger)]'
                  : 'border-[var(--color-border-subtle)]'
              }`}
            />
            {refinementError && (
              <p
                id="sidebar-refine-error"
                role="alert"
                className="mt-[var(--space-1)] flex items-center gap-1 text-[length:var(--type-meta)] font-medium text-[var(--color-status-danger)]"
              >
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{refinementError}</span>
              </p>
            )}
          </div>

          <Button type="submit" fullWidth disabled={isRefining}>
            {isRefining ? 'Updating...' : 'Update Results'}
          </Button>
        </form>

        {appliedRefinements.length > 0 && (
          <div className="mt-[var(--space-3)] space-y-[var(--space-2)] border-t border-[var(--color-border-subtle)] pt-[var(--space-3)]">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[length:var(--type-meta)] font-semibold text-[var(--color-text-muted)]">
                Active refinements
              </span>
              <button
                type="button"
                onClick={onResetRefinements}
                disabled={isRefining}
                className="inline-flex items-center gap-1 text-[length:var(--type-meta)] font-medium text-[var(--color-text-primary)] underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]"
              >
                <X className="h-3 w-3" aria-hidden="true" />
                <span>Clear</span>
              </button>
            </div>
            <ul className="space-y-1">
              {appliedRefinements.map((item, idx) => (
                <li
                  key={`${item}-${idx}`}
                  className="rounded-[var(--radius-sm)] border border-[var(--color-status-success-border)] bg-[var(--color-status-success-subtle)] px-[var(--space-2)] py-1 text-[length:var(--type-meta)] font-medium text-[var(--color-status-success)]"
                >
                  {item}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>
    </aside>
  );
}
