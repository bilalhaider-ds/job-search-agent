import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { Briefcase, Moon, RotateCcw, Sun } from 'lucide-react';
import type { KeyboardEvent } from 'react';
import type { JobTab } from '../types/job';
import { Button } from './ui/Button';

export type ThemeMode = 'light' | 'dark';

interface HeaderProps {
  theme: ThemeMode;
  onToggleTheme: () => void;
  activeTab: JobTab;
  pakistanCount: number;
  remoteCount: number;
  savedCount: number;
  isLoading: boolean;
  onSelectTab: (tab: JobTab) => void;
  onGoHome: () => void;
  onResetAll: () => void;
}

const TAB_ORDER: JobTab[] = ['pakistan', 'remote', 'saved'];

export function Header({
  theme,
  onToggleTheme,
  activeTab,
  pakistanCount,
  remoteCount,
  savedCount,
  isLoading,
  onSelectTab,
  onGoHome,
  onResetAll,
}: HeaderProps) {
  const prefersReducedMotion = useReducedMotion();

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, current: JobTab) {
    const idx = TAB_ORDER.indexOf(current);
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      onSelectTab(TAB_ORDER[(idx + 1) % TAB_ORDER.length]);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      onSelectTab(TAB_ORDER[(idx - 1 + TAB_ORDER.length) % TAB_ORDER.length]);
    }
  }

  const tabs: { id: JobTab; label: string; count: number }[] = [
    { id: 'pakistan', label: 'Pakistan', count: pakistanCount },
    { id: 'remote', label: 'Remote', count: remoteCount },
    { id: 'saved', label: 'Saved', count: savedCount },
  ];

  return (
    <header className="border-b border-[var(--color-border-subtle)] bg-[var(--color-surface-card)]">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-[var(--space-2)] px-[var(--space-2)] py-[var(--space-3)] sm:gap-[var(--space-3)] sm:px-[var(--space-6)] lg:px-[var(--space-8)]">
        <div className="flex min-w-0 items-center gap-[var(--space-2)] sm:gap-[var(--space-3)]">
          <button
            type="button"
            onClick={onGoHome}
            aria-label="RoleBridge home"
            title="Go to Home"
            className="inline-flex cursor-pointer items-center gap-[var(--space-2)] rounded-[var(--radius-sm)] transition-opacity duration-150 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-surface-card)] sm:gap-[var(--space-3)]"
          >
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-pill)] bg-[var(--color-accent)] text-[var(--color-accent-text)]">
              <Briefcase className="h-4 w-4" aria-hidden="true" />
            </div>
            <span className="text-[length:var(--type-title)] font-bold tracking-tight text-[var(--color-text-primary)]">
              RoleBridge
            </span>
          </button>
          <span className="hidden lg:inline-flex items-center gap-[var(--space-3)]">
            <span
              aria-hidden="true"
              className="h-[14px] w-px bg-[var(--color-border-subtle)]"
            />
            <span className="text-[length:var(--type-meta)] text-[var(--color-text-muted)]">
              Local tech. Global remote.
            </span>
          </span>
        </div>

        <nav
          role="tablist"
          aria-label="Job categories"
          className="relative order-3 grid w-full grid-cols-3 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] p-[var(--space-1)] md:order-2 md:w-auto md:min-w-[330px]"
        >
          {tabs.map((tab) => {
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                id={`tab-${tab.id}`}
                role="tab"
                type="button"
                aria-selected={isSelected}
                aria-controls={`panel-${tab.id}`}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => onSelectTab(tab.id)}
                onKeyDown={(e) => handleTabKeyDown(e, tab.id)}
                className={`relative inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-[var(--radius-pill)] px-[var(--space-2)] py-1.5 text-[length:var(--type-meta)] font-medium transition-opacity duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-1 sm:px-[var(--space-3)] sm:text-[length:var(--type-body)] ${
                  isSelected
                    ? 'text-[var(--color-accent-text)]'
                    : 'text-[var(--color-text-muted)] hover:text-[var(--color-text-primary)]'
                }`}
              >
                {isSelected && (
                  <motion.span
                    layoutId="active-tab-pill"
                    transition={{
                      duration: prefersReducedMotion ? 0.01 : 0.18,
                      ease: [0.16, 1, 0.3, 1],
                    }}
                    className="absolute inset-0 rounded-[var(--radius-pill)] bg-[var(--color-accent)]"
                  />
                )}
                <span className="relative z-10">{tab.label}</span>
                <span className="font-mono-tabular relative z-10 text-[length:var(--type-meta)] opacity-85">
                  ({tab.count})
                </span>
              </button>
            );
          })}
        </nav>

        <div className="order-2 flex items-center gap-[var(--space-2)] md:order-3">
          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={
              theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'
            }
            title={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            className="inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] text-[var(--color-text-primary)] transition-opacity duration-150 hover:border-[var(--color-border-strong)] hover:bg-[var(--color-surface-subtle)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-surface-card)]"
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={theme}
                initial={
                  prefersReducedMotion
                    ? { opacity: 0 }
                    : { opacity: 0, rotate: -30 }
                }
                animate={{ opacity: 1, rotate: 0 }}
                exit={
                  prefersReducedMotion
                    ? { opacity: 0 }
                    : { opacity: 0, rotate: 30 }
                }
                transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                className="inline-flex items-center justify-center"
              >
                {theme === 'light' ? (
                  <Moon className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Sun className="h-4 w-4" aria-hidden="true" />
                )}
              </motion.span>
            </AnimatePresence>
          </button>

          <Button
            variant="quiet"
            onClick={onResetAll}
            disabled={isLoading}
            aria-label="Reset search and session"
            className="px-[var(--space-3)]"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Reset</span>
          </Button>
        </div>
      </div>
    </header>
  );
}
