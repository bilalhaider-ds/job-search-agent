import type { DatePostedOption, JobListing } from '../types/job';
import { isSalaryDisclosed } from '../utils/jobHelpers';
import { Card } from './ui/Card';

const RECENCY_BADGE_LABELS: Record<DatePostedOption, string> = {
  today: 'Past 24 hours',
  '3days': 'Past 3 days',
  week: 'Past 7 days',
  month: 'Past 30 days',
  all: 'All time',
};

interface KpiStripProps {
  isLoading: boolean;
  activeDateWindow: DatePostedOption;
  pakistanJobs: JobListing[];
  remoteJobs: JobListing[];
}

export function KpiStrip({
  isLoading,
  activeDateWindow,
  pakistanJobs,
  remoteJobs,
}: KpiStripProps) {
  if (isLoading) {
    return (
      <section aria-label="Loading search metrics" className="space-y-[var(--space-2)]">
        <div className="grid grid-cols-2 gap-[var(--space-3)] lg:grid-cols-4">
          {[1, 2, 3, 4].map((item) => (
            <Card
              key={item}
              className="animate-pulse px-[var(--space-5)] py-[var(--space-4)]"
            >
              <div className="h-3 w-28 rounded bg-[var(--color-surface-subtle)]" />
              <div className="mt-[var(--space-2)] h-7 w-14 rounded bg-[var(--color-surface-subtle)]" />
            </Card>
          ))}
        </div>
      </section>
    );
  }

  const total = pakistanJobs.length + remoteJobs.length;
  const salaryListedCount = [...pakistanJobs, ...remoteJobs].filter((job) =>
    isSalaryDisclosed(job.salary)
  ).length;

  const items = [
    { label: 'Total Listings', value: String(total) },
    { label: 'Pakistan On-site / Hybrid', value: String(pakistanJobs.length) },
    { label: 'Worldwide Remote', value: String(remoteJobs.length) },
    { label: 'Salary Listed', value: String(salaryListedCount) },
  ];

  return (
    <section aria-label="Live search metrics" className="space-y-[var(--space-2)]">
      <div className="grid grid-cols-2 gap-[var(--space-3)] lg:grid-cols-4">
        {items.map((item) => (
          <Card key={item.label} className="px-[var(--space-5)] py-[var(--space-4)]">
            <p className="text-[length:var(--type-meta)] font-medium text-[var(--color-text-muted)]">
              {item.label}
            </p>
            <p className="font-mono-tabular mt-[var(--space-1)] text-[length:var(--type-display)] leading-tight font-bold text-[var(--color-text-primary)]">
              {item.value}
            </p>
          </Card>
        ))}
      </div>

      <div className="flex justify-end">
        <span className="inline-flex items-center rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] px-[var(--space-3)] py-1 text-[length:var(--type-meta)] font-medium text-[var(--color-text-muted)]">
          Window: {RECENCY_BADGE_LABELS[activeDateWindow]}
        </span>
      </div>
    </section>
  );
}
