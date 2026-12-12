import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { AlertCircle, Calendar, Lock, MapPin, Search } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import type { DatePostedOption, QuotaStatus, SearchFilters } from '../types/job';
import { Button } from './ui/Button';
import { Card } from './ui/Card';

const RECENCY_OPTIONS: { value: DatePostedOption; label: string }[] = [
  { value: 'today', label: 'Past 24 hours' },
  { value: '3days', label: 'Past 3 days' },
  { value: 'week', label: 'Past 7 days' },
  { value: 'month', label: 'Past 30 days' },
  { value: 'all', label: 'All time' },
];

const ROLE_SUGGESTIONS = [
  'Python Developer',
  'Junior Python Developer',
  'Backend Engineer (FastAPI / Django)',
  'Full-Stack Engineer (React + Node)',
  'Frontend Developer (React / TypeScript)',
  'Data Scientist',
  'Data Engineer',
  'Data Analyst',
  'Machine Learning Engineer',
  'DevOps Engineer',
  'Cloud Engineer (AWS / Kubernetes)',
  'Site Reliability Engineer',
  'Cybersecurity Analyst',
  'SOC Analyst',
  'QA Automation Engineer',
  'Mobile Developer (Flutter / React Native)',
  'UI/UX Designer',
];

const CITY_SUGGESTIONS = [
  'Lahore',
  'Karachi',
  'Islamabad',
  'Rawalpindi',
  'Faisalabad',
  'Multan',
  'Peshawar',
];

interface SearchFilterBarProps {
  phase: 'launchpad' | 'workspace';
  filters: SearchFilters;
  quota: QuotaStatus | null;
  queryError: string | null;
  isLoading: boolean;
  onQueryChange: (value: string) => void;
  onCityChange: (value: string) => void;
  onDatePostedChange: (value: DatePostedOption) => void;
  onSubmit: () => void;
  onOwnerLogout: () => void;
}

export function SearchFilterBar({
  phase,
  filters,
  quota,
  queryError,
  isLoading,
  onQueryChange,
  onCityChange,
  onDatePostedChange,
  onSubmit,
  onOwnerLogout,
}: SearchFilterBarProps) {
  const prefersReducedMotion = useReducedMotion();

  const [roleDropdownOpen, setRoleDropdownOpen] = useState(false);
  const [roleActiveIndex, setRoleActiveIndex] = useState(-1);
  const [cityDropdownOpen, setCityDropdownOpen] = useState(false);
  const [cityActiveIndex, setCityActiveIndex] = useState(-1);

  const roleBoxRef = useRef<HTMLDivElement | null>(null);
  const cityBoxRef = useRef<HTMLDivElement | null>(null);

  const trimmedRole = filters.query.trim().toLowerCase();
  const matchingRoles = ROLE_SUGGESTIONS.filter((item) => {
    if (!trimmedRole) return true;
    const lower = item.toLowerCase();
    return lower.includes(trimmedRole) && lower !== trimmedRole;
  }).slice(0, 6);

  const trimmedCity = filters.city.trim().toLowerCase();
  const matchingCities = CITY_SUGGESTIONS.filter((item) => {
    if (!trimmedCity) return true;
    const lower = item.toLowerCase();
    return lower.includes(trimmedCity) && lower !== trimmedCity;
  }).slice(0, 6);

  useEffect(() => {
    function handleOutsideClick(event: MouseEvent) {
      const target = event.target as Node;
      if (roleBoxRef.current && !roleBoxRef.current.contains(target)) {
        setRoleDropdownOpen(false);
        setRoleActiveIndex(-1);
      }
      if (cityBoxRef.current && !cityBoxRef.current.contains(target)) {
        setCityDropdownOpen(false);
        setCityActiveIndex(-1);
      }
    }
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  const isOwnerUnlimited = Boolean(quota?.unlimited);
  const isQuotaExhausted =
    quota !== null && !quota.unlimited && quota.remaining === 0;
  const effectiveLimit = quota?.limit ?? 5;
  const quotaClarification = `Only ${effectiveLimit} live searches are allowed per day. Sidebar filters and Saved jobs do not use your quota.`;

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isQuotaExhausted) return;
    setRoleDropdownOpen(false);
    setCityDropdownOpen(false);
    setRoleActiveIndex(-1);
    setCityActiveIndex(-1);
    onSubmit();
  }

  function handleRoleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!roleDropdownOpen || matchingRoles.length === 0) {
      if (event.key === 'ArrowDown' && matchingRoles.length > 0) {
        event.preventDefault();
        setRoleDropdownOpen(true);
        setRoleActiveIndex(0);
      }
      return;
    }

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setRoleActiveIndex((prev) => (prev + 1) % matchingRoles.length);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setRoleActiveIndex((prev) =>
        prev <= 0 ? matchingRoles.length - 1 : prev - 1
      );
    } else if (event.key === 'Enter' && roleActiveIndex >= 0) {
      event.preventDefault();
      onQueryChange(matchingRoles[roleActiveIndex]);
      setRoleDropdownOpen(false);
      setRoleActiveIndex(-1);
    } else if (event.key === 'Escape') {
      setRoleDropdownOpen(false);
      setRoleActiveIndex(-1);
    }
  }

  function handleCityKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!cityDropdownOpen || matchingCities.length === 0) {
      if (event.key === 'ArrowDown' && matchingCities.length > 0) {
        event.preventDefault();
        setCityDropdownOpen(true);
        setCityActiveIndex(0);
      }
      return;
    }

    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setCityActiveIndex((prev) => (prev + 1) % matchingCities.length);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setCityActiveIndex((prev) =>
        prev <= 0 ? matchingCities.length - 1 : prev - 1
      );
    } else if (event.key === 'Enter' && cityActiveIndex >= 0) {
      event.preventDefault();
      onCityChange(matchingCities[cityActiveIndex]);
      setCityDropdownOpen(false);
      setCityActiveIndex(-1);
    } else if (event.key === 'Escape') {
      setCityDropdownOpen(false);
      setCityActiveIndex(-1);
    }
  }

  const showRoleList = roleDropdownOpen && matchingRoles.length > 0;
  const showCityList =
    cityDropdownOpen &&
    filters.locationMode !== 'remote_only' &&
    matchingCities.length > 0;

  return (
    <motion.div
      layout
      transition={{
        duration: prefersReducedMotion ? 0.01 : 0.2,
        ease: [0.16, 1, 0.3, 1],
      }}
      className="space-y-[var(--space-2)]"
    >
      <Card as="section" aria-label="Search bar" className="p-[var(--space-3)]">
        <form onSubmit={handleFormSubmit} noValidate>
          <div className="grid grid-cols-1 gap-[var(--space-2)] sm:grid-cols-12 sm:items-center">
            {/* Role Input with Autocomplete Suggestions */}
            <div ref={roleBoxRef} className="relative sm:col-span-12 lg:col-span-5">
              <label htmlFor="role-query-input" className="sr-only">
                Role or Keywords
              </label>
              <div className="relative">
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-[var(--space-3)] h-4 w-4 -translate-y-1/2 text-[var(--color-text-muted)]"
                />
                <input
                  id="role-query-input"
                  name="query"
                  type="text"
                  role="combobox"
                  aria-autocomplete="list"
                  aria-expanded={showRoleList}
                  aria-controls="role-suggestions-listbox"
                  aria-activedescendant={
                    showRoleList && roleActiveIndex >= 0
                      ? `role-suggestion-${roleActiveIndex}`
                      : undefined
                  }
                  aria-invalid={Boolean(queryError)}
                  aria-describedby={queryError ? 'role-query-error' : undefined}
                  required
                  autoComplete="off"
                  value={filters.query}
                  onFocus={() => setRoleDropdownOpen(true)}
                  onChange={(e) => {
                    onQueryChange(e.target.value);
                    setRoleDropdownOpen(true);
                    setRoleActiveIndex(-1);
                  }}
                  onKeyDown={handleRoleKeyDown}
                  placeholder="Search roles or stack (e.g., Python Developer)"
                  className={`w-full rounded-[var(--radius-sm)] border bg-[var(--color-surface-card)] py-[var(--space-2)] pr-[var(--space-3)] pl-9 text-[length:var(--type-body)] text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] transition-opacity duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                    queryError
                      ? 'border-[var(--color-status-danger)]'
                      : 'border-[var(--color-border-subtle)]'
                  }`}
                />
              </div>

              {showRoleList && (
                <ul
                  id="role-suggestions-listbox"
                  role="listbox"
                  aria-label="Role suggestions"
                  className="overscroll-contain absolute right-0 left-0 z-30 mt-[var(--space-1)] max-h-60 overflow-y-auto rounded-[var(--radius-md)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] p-[var(--space-1)] shadow-[var(--shadow-elevated)]"
                >
                  {matchingRoles.map((suggestion, index) => {
                    const isActive = index === roleActiveIndex;
                    return (
                      <li
                        key={suggestion}
                        id={`role-suggestion-${index}`}
                        role="option"
                        aria-selected={isActive}
                        onMouseDown={(e) => {
                          e.preventDefault();
                          onQueryChange(suggestion);
                          setRoleDropdownOpen(false);
                          setRoleActiveIndex(-1);
                        }}
                        onMouseEnter={() => setRoleActiveIndex(index)}
                        className={`flex cursor-pointer items-center gap-[var(--space-2)] rounded-[var(--radius-sm)] px-[var(--space-3)] py-[var(--space-2)] text-[length:var(--type-body)] transition-opacity duration-150 ${
                          isActive
                            ? 'bg-[var(--color-surface-subtle)] font-medium text-[var(--color-text-primary)]'
                            : 'text-[var(--color-text-primary)] hover:bg-[var(--color-surface-subtle)]'
                        }`}
                      >
                        <Search
                          aria-hidden="true"
                          className="h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)]"
                        />
                        <span className="truncate">{suggestion}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            {/* Pakistan City Input with Autocomplete Suggestions */}
            <div ref={cityBoxRef} className="relative sm:col-span-5 lg:col-span-3">
              <label htmlFor="city-input" className="sr-only">
                Pakistan City (Optional)
              </label>
              <div className="relative">
                <MapPin
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-[var(--space-3)] h-4 w-4 -translate-y-1/2 text-[var(--color-text-muted)]"
                />
                <input
                  id="city-input"
                  name="city"
                  type="text"
                  role="combobox"
                  aria-autocomplete="list"
                  aria-expanded={showCityList}
                  aria-controls="city-suggestions-listbox"
                  aria-activedescendant={
                    showCityList && cityActiveIndex >= 0
                      ? `city-suggestion-${cityActiveIndex}`
                      : undefined
                  }
                  autoComplete="off"
                  value={filters.city}
                  disabled={filters.locationMode === 'remote_only'}
                  onFocus={() => setCityDropdownOpen(true)}
                  onChange={(e) => {
                    onCityChange(e.target.value);
                    setCityDropdownOpen(true);
                    setCityActiveIndex(-1);
                  }}
                  onKeyDown={handleCityKeyDown}
                  placeholder={
                    filters.locationMode === 'remote_only'
                      ? 'Remote Only active'
                      : 'Pakistan city (optional)'
                  }
                  className="w-full rounded-[var(--radius-sm)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] py-[var(--space-2)] pr-[var(--space-3)] pl-9 text-[length:var(--type-body)] text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] transition-opacity duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] disabled:cursor-not-allowed disabled:bg-[var(--color-surface-subtle)] disabled:opacity-60"
                />
              </div>

              {showCityList && (
                <ul
                  id="city-suggestions-listbox"
                  role="listbox"
                  aria-label="Pakistan city suggestions"
                  className="overscroll-contain absolute right-0 left-0 z-30 mt-[var(--space-1)] max-h-56 overflow-y-auto rounded-[var(--radius-md)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] p-[var(--space-1)] shadow-[var(--shadow-elevated)]"
                >
                  {matchingCities.map((city, index) => {
                    const isActive = index === cityActiveIndex;
                    return (
                      <li
                        key={city}
                        id={`city-suggestion-${index}`}
                        role="option"
                        aria-selected={isActive}
                        onMouseDown={(e) => {
                          e.preventDefault();
                          onCityChange(city);
                          setCityDropdownOpen(false);
                          setCityActiveIndex(-1);
                        }}
                        onMouseEnter={() => setCityActiveIndex(index)}
                        className={`flex cursor-pointer items-center gap-[var(--space-2)] rounded-[var(--radius-sm)] px-[var(--space-3)] py-[var(--space-2)] text-[length:var(--type-body)] transition-opacity duration-150 ${
                          isActive
                            ? 'bg-[var(--color-surface-subtle)] font-medium text-[var(--color-text-primary)]'
                            : 'text-[var(--color-text-primary)] hover:bg-[var(--color-surface-subtle)]'
                        }`}
                      >
                        <MapPin
                          aria-hidden="true"
                          className="h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)]"
                        />
                        <span>{city}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            <div className="relative sm:col-span-4 lg:col-span-2">
              <label htmlFor="date-posted-select" className="sr-only">
                Recency window
              </label>
              <Calendar
                className="pointer-events-none absolute top-1/2 left-[var(--space-3)] h-4 w-4 -translate-y-1/2 text-[var(--color-text-muted)]"
                aria-hidden="true"
              />
              <select
                id="date-posted-select"
                name="datePosted"
                value={filters.datePosted}
                onChange={(e) => onDatePostedChange(e.target.value as DatePostedOption)}
                className="w-full cursor-pointer rounded-[var(--radius-sm)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-card)] py-[var(--space-2)] pr-[var(--space-2)] pl-9 text-[length:var(--type-body)] text-[var(--color-text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]"
              >
                {RECENCY_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="sm:col-span-3 lg:col-span-2">
              <Button
                type="submit"
                disabled={isLoading || isQuotaExhausted}
                aria-disabled={isLoading || isQuotaExhausted}
                fullWidth
                title={
                  isQuotaExhausted
                    ? quotaClarification
                    : undefined
                }
                aria-label={
                  isQuotaExhausted
                    ? `Search disabled: ${quotaClarification}`
                    : undefined
                }
              >
                {isLoading ? 'Searching...' : 'Search'}
              </Button>
            </div>
          </div>
        </form>
      </Card>

      {isOwnerUnlimited ? (
        <div
          className={`flex flex-wrap items-center gap-[var(--space-2)] px-[var(--space-1)] ${
            phase === 'launchpad' ? 'justify-center' : 'justify-between'
          }`}
        >
          <div
            role="status"
            aria-live="polite"
            className="font-mono-tabular inline-flex items-center gap-2 rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] px-[var(--space-3)] py-1 text-[length:var(--type-meta)] text-[var(--color-text-muted)]"
          >
            <span>Owner mode · Unlimited</span>
            <span aria-hidden="true" className="opacity-40">
              ·
            </span>
            <button
              type="button"
              onClick={onOwnerLogout}
              aria-label="Sign out of owner mode"
              className="inline-flex items-center gap-1 font-medium text-[var(--color-text-primary)] underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]"
            >
              <Lock className="h-3 w-3" aria-hidden="true" />
              <span>Sign out</span>
            </button>
          </div>
        </div>
      ) : phase === 'launchpad' ? (
        <p
          role="status"
          aria-live="polite"
          title={quotaClarification}
          className="font-mono-tabular text-center text-[length:var(--type-meta)] text-[var(--color-text-muted)]"
        >
          {quota && quota.limit !== null && quota.remaining !== null
            ? `Limit: ${quota.limit} searches allowed per day · ${quota.remaining} remaining today`
            : 'Limit: 5 searches allowed per day'}
        </p>
      ) : (
        quota &&
        quota.limit !== null &&
        quota.remaining !== null && (
          <div className="flex flex-wrap items-center justify-between gap-[var(--space-2)] px-[var(--space-1)]">
            <div
              role="status"
              aria-live="polite"
              title={quotaClarification}
              aria-label={quotaClarification}
              className={`font-mono-tabular inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border px-[var(--space-3)] py-1 text-[length:var(--type-meta)] ${
                isQuotaExhausted
                  ? 'border-[var(--color-status-danger-border)] bg-[var(--color-status-danger-subtle)] font-medium text-[var(--color-status-danger)]'
                  : 'border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] text-[var(--color-text-muted)]'
              }`}
            >
              {isQuotaExhausted && (
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              )}
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={`${quota.used}-${quota.limit}-${isQuotaExhausted}`}
                  initial={
                    prefersReducedMotion ? { opacity: 0 } : { opacity: 0, y: 4 }
                  }
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                >
                  {isQuotaExhausted
                    ? `Daily limit reached (${quota.used}/${quota.limit} used) · Resets at 00:00 UTC`
                    : `${quota.remaining} of ${quota.limit} daily searches left`}
                </motion.span>
              </AnimatePresence>
            </div>
          </div>
        )
      )}

      {isQuotaExhausted && quota && quota.limit !== null && (
        <p
          role="status"
          className="px-[var(--space-1)] text-center text-[length:var(--type-meta)] font-medium text-[var(--color-status-danger)] sm:text-left"
        >
          You&apos;ve used all {quota.limit} searches allowed for today. You can still filter current listings or check back at 00:00 UTC.
        </p>
      )}

      {queryError && (
        <p
          id="role-query-error"
          role="alert"
          className="flex items-center gap-1.5 px-[var(--space-2)] text-[length:var(--type-meta)] font-medium text-[var(--color-status-danger)]"
        >
          <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{queryError}</span>
        </p>
      )}
    </motion.div>
  );
}
