import { motion, useReducedMotion } from 'framer-motion';
import { ArrowUpRight, Bookmark } from 'lucide-react';
import type { KeyboardEvent } from 'react';
import type { JobListing } from '../types/job';
import {
  formatCompactSalary,
  formatShortJobType,
  formatShortWorkMode,
  getCompanyInitials,
  isSafeHttpUrl,
} from '../utils/jobHelpers';
import { Button } from './ui/Button';
import { Card } from './ui/Card';

interface JobCardProps {
  job: JobListing;
  index: number;
  isSelected: boolean;
  isSaved: boolean;
  onSelect: () => void;
  onToggleSave: () => void;
}

export function JobCard({
  job,
  index,
  isSelected,
  isSaved,
  onSelect,
  onToggleSave,
}: JobCardProps) {
  const prefersReducedMotion = useReducedMotion();
  const initials = getCompanyInitials(job.company_name);
  const workModeLabel = formatShortWorkMode(job.work_mode);
  const jobTypeLabel = formatShortJobType(job.job_type);
  const salaryInfo = formatCompactSalary(job.salary);
  const hasSafeApplyLink = isSafeHttpUrl(job.apply_link);

  function handleCardKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.target !== event.currentTarget) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onSelect();
    }
  }

  return (
    <motion.div
      initial={prefersReducedMotion ? { opacity: 0 } : { opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      whileHover={prefersReducedMotion ? undefined : { y: -2 }}
      whileTap={prefersReducedMotion ? undefined : { scale: 0.99 }}
      transition={{
        duration: 0.18,
        ease: [0.16, 1, 0.3, 1],
        delay: prefersReducedMotion || index >= 6 ? 0 : index * 0.025,
      }}
      className="min-w-0"
    >
      <Card
        as="article"
        variant={isSelected ? 'inverse' : 'default'}
        tabIndex={0}
        onClick={onSelect}
        onKeyDown={handleCardKeyDown}
        aria-label={`${job.job_title} at ${job.company_name}${isSelected ? ' (selected)' : ''}`}
        className="flex h-full min-h-[224px] min-w-0 cursor-pointer flex-col justify-between p-[var(--space-4)] sm:p-[var(--space-5)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-surface-canvas)]"
      >
        <div>
          <div className="flex items-center justify-between gap-[var(--space-2)]">
            <div className="flex items-center gap-[var(--space-2)]">
              <div
                aria-hidden="true"
                className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-[var(--radius-pill)] text-[length:var(--type-meta)] font-bold ${
                  isSelected
                    ? 'bg-[var(--color-surface-inverse-subtle)] text-[var(--color-text-inverse)]'
                    : 'border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]'
                }`}
              >
                {initials}
              </div>
              <span
                className={`font-mono-tabular rounded-[var(--radius-pill)] px-[var(--space-2)] py-1 text-[length:var(--type-meta)] ${
                  isSelected
                    ? 'bg-[var(--color-surface-inverse-subtle)] text-[var(--color-text-inverse-muted)]'
                    : 'bg-[var(--color-surface-subtle)] text-[var(--color-text-muted)]'
                }`}
              >
                {job.posted_time}
              </span>
            </div>

            <button
              type="button"
              aria-pressed={isSaved}
              aria-label={
                isSaved
                  ? `Remove ${job.job_title} from saved jobs`
                  : `Save ${job.job_title}`
              }
              onClick={(e) => {
                e.stopPropagation();
                onToggleSave();
              }}
              className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-pill)] border transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                isSelected
                  ? isSaved
                    ? 'border-[var(--color-text-inverse)] bg-[var(--color-text-inverse)] text-[var(--color-surface-inverse)]'
                    : 'border-[var(--color-border-inverse)] bg-[var(--color-surface-inverse-subtle)] text-[var(--color-text-inverse-muted)] hover:text-[var(--color-text-inverse)]'
                  : isSaved
                    ? 'border-[var(--color-accent)] bg-[var(--color-accent)] text-[var(--color-accent-text)]'
                    : 'border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] text-[var(--color-text-muted)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text-primary)]'
              }`}
            >
              <motion.span
                key={isSaved ? 'saved' : 'unsaved'}
                initial={prefersReducedMotion ? { opacity: 0.85 } : { scale: 0.9 }}
                animate={
                  prefersReducedMotion ? { opacity: 1 } : { scale: [0.9, 1.08, 1] }
                }
                transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                className="inline-flex items-center justify-center"
              >
                <Bookmark
                  className={`h-3.5 w-3.5 ${isSaved ? 'fill-current' : ''}`}
                  aria-hidden="true"
                />
              </motion.span>
            </button>
          </div>

          <div className="mt-[var(--space-4)] space-y-[var(--space-2)]">
            <p
              className={`text-[length:var(--type-meta)] ${
                isSelected
                  ? 'text-[var(--color-text-inverse-muted)]'
                  : 'text-[var(--color-text-muted)]'
              }`}
            >
              <span
                className={`font-semibold ${
                  isSelected
                    ? 'text-[var(--color-text-inverse)]'
                    : 'text-[var(--color-text-primary)]'
                }`}
              >
                {job.company_name}
              </span>
              <span className="mx-1.5 opacity-50">·</span>
              <span>{job.source}</span>
            </p>

            <h3
              className={`line-clamp-2 text-[length:var(--type-title)] leading-snug font-bold ${
                isSelected
                  ? 'text-[var(--color-text-inverse)]'
                  : 'text-[var(--color-text-primary)]'
              }`}
            >
              {job.job_title}
            </h3>

            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`rounded-[var(--radius-pill)] px-[var(--space-2)] py-0.5 text-[length:var(--type-meta)] font-medium ${
                  isSelected
                    ? 'bg-[var(--color-surface-inverse-subtle)] text-[var(--color-text-inverse)]'
                    : 'bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]'
                }`}
              >
                {workModeLabel}
              </span>
              <span
                className={`rounded-[var(--radius-pill)] px-[var(--space-2)] py-0.5 text-[length:var(--type-meta)] font-medium ${
                  isSelected
                    ? 'bg-[var(--color-surface-inverse-subtle)] text-[var(--color-text-inverse)]'
                    : 'bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]'
                }`}
              >
                {jobTypeLabel}
              </span>
            </div>

            <p
              className={`font-mono-tabular pt-0.5 text-[length:var(--type-body)] font-semibold ${
                salaryInfo.disclosed
                  ? isSelected
                    ? 'text-[var(--color-text-inverse)]'
                    : 'text-[var(--color-text-primary)]'
                  : isSelected
                    ? 'font-normal text-[var(--color-text-inverse-muted)]'
                    : 'font-normal text-[var(--color-text-muted)]'
              }`}
            >
              {salaryInfo.text}
            </p>
          </div>
        </div>

        <div
          className={`mt-[var(--space-4)] flex items-center justify-between gap-[var(--space-2)] border-t pt-[var(--space-3)] ${
            isSelected
              ? 'border-[var(--color-border-inverse)]'
              : 'border-[var(--color-border-subtle)]'
          }`}
        >
          <span
            title={job.location}
            className={`min-w-0 flex-1 truncate text-[length:var(--type-meta)] ${
              isSelected
                ? 'text-[var(--color-text-inverse-muted)]'
                : 'text-[var(--color-text-muted)]'
            }`}
          >
            {job.location}
          </span>

          {hasSafeApplyLink ? (
            <a
              href={job.apply_link.trim()}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => e.stopPropagation()}
              aria-label={`Apply for ${job.job_title} at ${job.company_name} (opens in a new tab)`}
              className={`inline-flex min-h-[34px] shrink-0 items-center gap-1 whitespace-nowrap rounded-[var(--radius-pill)] px-[var(--space-4)] py-1.5 text-[length:var(--type-meta)] font-semibold transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2 ${
                isSelected
                  ? 'bg-[var(--color-text-inverse)] text-[var(--color-surface-inverse)] hover:opacity-90'
                  : 'bg-[var(--color-accent)] text-[var(--color-accent-text)] hover:bg-[var(--color-accent-hover)]'
              }`}
            >
              <span>Apply</span>
              <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          ) : (
            <Button
              variant="quiet"
              disabled
              onClick={(e) => e.stopPropagation()}
              aria-label="Apply link unavailable"
              className="px-[var(--space-3)] py-1 text-[length:var(--type-meta)]"
            >
              Link unavailable
            </Button>
          )}
        </div>
      </Card>
    </motion.div>
  );
}
