import type { HTMLAttributes } from 'react';

export type CardVariant = 'default' | 'inverse';

interface CardProps extends HTMLAttributes<HTMLElement> {
  variant?: CardVariant;
  as?: 'div' | 'section' | 'aside' | 'article';
}

export function Card({
  variant = 'default',
  as: Component = 'div',
  className = '',
  children,
  ...rest
}: CardProps) {
  const variantStyles =
    variant === 'inverse'
      ? 'border-[var(--color-border-inverse)] bg-[var(--color-surface-inverse)] text-[var(--color-text-inverse)] shadow-[var(--shadow-elevated)]'
      : 'border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] text-[var(--color-text-primary)] shadow-[var(--shadow-card)]';

  return (
    <Component
      className={[
        'rounded-[var(--radius-lg)] border',
        variantStyles,
        className,
      ]
        .filter(Boolean)
        .join(' ')}
      {...rest}
    >
      {children}
    </Component>
  );
}
