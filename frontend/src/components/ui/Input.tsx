import type { InputHTMLAttributes, ReactNode } from 'react';

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hideLabel?: boolean;
  error?: string | null;
  errorId?: string;
  leadingIcon?: ReactNode;
}

export function Input({
  id,
  label,
  hideLabel = false,
  error,
  errorId,
  leadingIcon,
  className = '',
  ...rest
}: InputProps) {
  return (
    <div className="w-full">
      <label
        htmlFor={id}
        className={
          hideLabel
            ? 'sr-only'
            : 'mb-[var(--space-1)] block text-[length:var(--type-meta)] font-semibold text-[var(--color-text-primary)]'
        }
      >
        {label}
      </label>
      <div className="relative">
        {leadingIcon && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-[var(--space-3)] -translate-y-1/2 text-[var(--color-text-muted)]"
          >
            {leadingIcon}
          </span>
        )}
        <input
          id={id}
          aria-invalid={Boolean(error)}
          aria-describedby={error && errorId ? errorId : undefined}
          className={[
            'w-full rounded-[var(--radius-sm)] border bg-[var(--color-surface-card)] py-[var(--space-2)] pr-[var(--space-3)] text-[length:var(--type-body)] text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)]',
            'transition-opacity duration-150 ease-out',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]',
            'disabled:cursor-not-allowed disabled:bg-[var(--color-surface-subtle)] disabled:opacity-60',
            leadingIcon ? 'pl-9' : 'pl-[var(--space-3)]',
            error
              ? 'border-[var(--color-status-danger)]'
              : 'border-[var(--color-border-subtle)]',
            className,
          ]
            .filter(Boolean)
            .join(' ')}
          {...rest}
        />
      </div>
    </div>
  );
}
