import { AnimatePresence, MotionConfig } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import { Footer } from './components/Footer';
import { Header, type ThemeMode } from './components/Header';
import { JobCard } from './components/JobCard';
import { KpiStrip } from './components/KpiStrip';
import { Launchpad } from './components/Launchpad';
import { LeftSidebar } from './components/LeftSidebar';
import { SearchFilterBar } from './components/SearchFilterBar';
import { EmptyState, ErrorState, LoadingState } from './components/StateViews';
import { Button } from './components/ui/Button';
import {
  refineJobsApi,
  resetSessionApi,
  searchJobsApi,
} from './services/jobSearchService';
import type {
  DatePostedOption,
  JobListing,
  JobTab,
  JobTypeOption,
  LocationMode,
  SearchFilters,
} from './types/job';
import { getJobKey, getStableJobId } from './utils/jobHelpers';

const THEME_STORAGE_KEY = 'rolebridge-theme';

const INITIAL_FILTERS: SearchFilters = {
  query: '',
  jobTypes: [],
  datePosted: 'week',
  locationMode: 'dual',
  city: '',
};

const PAGE_SIZE = 24;

function getInitialTheme(): ThemeMode {
  if (typeof window === 'undefined') return 'light';
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (stored === 'light' || stored === 'dark') {
      return stored;
    }
    if (window.matchMedia('(prefers-color-scheme: dark)').matches) {
      return 'dark';
    }
  } catch {
    // Ignore storage access errors
  }
  return 'light';
}

function matchesJobTypeSelection(
  jobs: JobListing[],
  selectedTypes: JobTypeOption[]
): JobListing[] {
  if (selectedTypes.length === 0) return jobs;
  return jobs.filter((job) => {
    const normalized = job.job_type.toUpperCase();
    return selectedTypes.some((type) => normalized.includes(type));
  });
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [filters, setFilters] = useState<SearchFilters>(INITIAL_FILTERS);
  const [pakistanJobs, setPakistanJobs] = useState<JobListing[]>([]);
  const [remoteJobs, setRemoteJobs] = useState<JobListing[]>([]);
  const [savedJobs, setSavedJobs] = useState<JobListing[]>([]);
  const [activeTab, setActiveTab] = useState<JobTab>('pakistan');
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [visibleLimit, setVisibleLimit] = useState<number>(PAGE_SIZE);
  const [hasSearched, setHasSearched] = useState(false);
  const [activeDateWindow, setActiveDateWindow] = useState<DatePostedOption>('week');
  const [isLoading, setIsLoading] = useState(false);
  const [isRefining, setIsRefining] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [queryError, setQueryError] = useState<string | null>(null);
  const [appliedRefinements, setAppliedRefinements] = useState<string[]>([]);
  const [lastSubmittedFilters, setLastSubmittedFilters] = useState<SearchFilters | null>(
    null
  );

  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage access errors
    }
  }, [theme]);

  async function runSearch(searchFilters: SearchFilters) {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsLoading(true);
    setErrorMessage(null);
    setLastSubmittedFilters(searchFilters);
    setVisibleLimit(PAGE_SIZE);

    try {
      const data = await searchJobsApi(searchFilters, sessionId, {
        signal: controller.signal,
      });
      setSessionId(data.sessionId);
      setPakistanJobs(data.pakistanJobs);
      setRemoteJobs(data.remoteJobs);
      setActiveDateWindow(data.datePosted);
      setHasSearched(true);
      setAppliedRefinements([]);

      const nextTab: JobTab =
        searchFilters.locationMode === 'remote_only'
          ? 'remote'
          : activeTab === 'saved'
            ? 'pakistan'
            : activeTab;
      setActiveTab(nextTab);

      const nextList = nextTab === 'pakistan' ? data.pakistanJobs : data.remoteJobs;
      setSelectedJobId(nextList.length > 0 ? getStableJobId(nextList[0]) : null);
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Unable to complete the job search. Please retry.'
      );
    } finally {
      if (abortControllerRef.current === controller) {
        setIsLoading(false);
      }
    }
  }

  function handleSearchSubmit() {
    if (!filters.query.trim()) {
      setQueryError('Please enter a role, stack, or keyword before searching.');
      return;
    }
    setQueryError(null);
    void runSearch({ ...filters });
  }

  function handleQuickLaunch(role: string) {
    setFilters((prev) => ({ ...prev, query: role }));
    setQueryError(null);
    document.getElementById('role-query-input')?.focus();
  }

  function handleRetry() {
    if (lastSubmittedFilters) {
      void runSearch(lastSubmittedFilters);
      return;
    }
    handleSearchSubmit();
  }

  async function handleResetAll() {
    abortControllerRef.current?.abort();
    setIsLoading(false);
    setIsRefining(false);
    setErrorMessage(null);
    setQueryError(null);
    setFilters(INITIAL_FILTERS);
    setPakistanJobs([]);
    setRemoteJobs([]);
    setAppliedRefinements([]);
    setHasSearched(false);
    setActiveDateWindow('week');
    setLastSubmittedFilters(null);
    setSelectedJobId(null);
    setVisibleLimit(PAGE_SIZE);
    setActiveTab('pakistan');

    try {
      const nextSid = await resetSessionApi(sessionId);
      setSessionId(nextSid);
    } catch {
      setSessionId(null);
    }
  }

  async function handleApplyRefinement(instruction: string): Promise<boolean> {
    if (!sessionId) return false;
    setIsRefining(true);
    setErrorMessage(null);
    try {
      const data = await refineJobsApi({
        sessionId,
        instruction,
      });
      setPakistanJobs(data.pakistanJobs);
      setRemoteJobs(data.remoteJobs);
      setAppliedRefinements((prev) => [...prev, instruction.trim()]);
      setVisibleLimit(PAGE_SIZE);
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Unable to apply refinement.'
      );
      return false;
    } finally {
      setIsRefining(false);
    }
  }

  async function handleResetRefinements() {
    if (!sessionId) {
      setAppliedRefinements([]);
      return;
    }
    setIsRefining(true);
    setErrorMessage(null);
    try {
      const data = await refineJobsApi({
        sessionId,
        resetFilters: true,
      });
      setPakistanJobs(data.pakistanJobs);
      setRemoteJobs(data.remoteJobs);
      setAppliedRefinements([]);
      setVisibleLimit(PAGE_SIZE);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Unable to clear refinements.'
      );
    } finally {
      setIsRefining(false);
    }
  }

  function handleResetSidebarFilters() {
    setFilters((prev) => ({
      ...prev,
      jobTypes: [],
      locationMode: 'dual',
    }));
    if (appliedRefinements.length > 0) {
      void handleResetRefinements();
    }
  }

  function handleToggleJobType(jobType: JobTypeOption) {
    setFilters((prev) => ({
      ...prev,
      jobTypes: prev.jobTypes.includes(jobType)
        ? prev.jobTypes.filter((item) => item !== jobType)
        : [...prev.jobTypes, jobType],
    }));
  }

  function handleLocationModeChange(mode: LocationMode) {
    setFilters((prev) => ({
      ...prev,
      locationMode: mode,
      city: mode === 'remote_only' ? '' : prev.city,
    }));
    if (mode === 'remote_only' && activeTab === 'pakistan') {
      setActiveTab('remote');
    }
  }

  function handleToggleSaveJob(job: JobListing) {
    const id = getStableJobId(job);
    setSavedJobs((prev) => {
      const exists = prev.some((item) => getStableJobId(item) === id);
      if (exists) {
        return prev.filter((item) => getStableJobId(item) !== id);
      }
      return [job, ...prev];
    });
  }

  const basePakistanJobs =
    filters.locationMode === 'remote_only' ? [] : pakistanJobs;
  const visiblePakistanJobs = matchesJobTypeSelection(
    basePakistanJobs,
    filters.jobTypes
  );
  const visibleRemoteJobs = matchesJobTypeSelection(
    remoteJobs,
    filters.jobTypes
  );

  const savedJobIdSet = new Set(savedJobs.map((job) => getStableJobId(job)));

  const activeJobs =
    activeTab === 'pakistan'
      ? visiblePakistanJobs
      : activeTab === 'remote'
        ? visibleRemoteJobs
        : savedJobs;

  const displayedJobs = activeJobs.slice(0, visibleLimit);
  const hasMoreJobs = activeJobs.length > visibleLimit;

  const activeTabLabel =
    activeTab === 'pakistan'
      ? 'Pakistan (On-site & Hybrid)'
      : activeTab === 'remote'
        ? 'Remote (Worldwide)'
        : 'Saved';

  const selectedExistsInVisible =
    selectedJobId !== null &&
    displayedJobs.some((job) => getStableJobId(job) === selectedJobId);
  const effectiveSelectedId = selectedExistsInVisible
    ? selectedJobId
    : displayedJobs.length > 0
      ? getStableJobId(displayedJobs[0])
      : null;

  const isLaunchpadPhase =
    !hasSearched && !isLoading && !errorMessage && activeTab !== 'saved';

  const searchBarNode = (
    <SearchFilterBar
      filters={filters}
      queryError={queryError}
      isLoading={isLoading}
      onQueryChange={(value) => {
        setFilters((prev) => ({ ...prev, query: value }));
        if (queryError && value.trim()) setQueryError(null);
      }}
      onCityChange={(value) => setFilters((prev) => ({ ...prev, city: value }))}
      onDatePostedChange={(value: DatePostedOption) =>
        setFilters((prev) => ({ ...prev, datePosted: value }))
      }
      onSubmit={handleSearchSubmit}
    />
  );

  return (
    <MotionConfig reducedMotion="user">
      <div className="bg-canvas-dots flex min-h-screen flex-col text-[var(--color-text-primary)]">
        <Header
          theme={theme}
          onToggleTheme={() =>
            setTheme((prev) => (prev === 'light' ? 'dark' : 'light'))
          }
          activeTab={activeTab}
          pakistanCount={visiblePakistanJobs.length}
          remoteCount={visibleRemoteJobs.length}
          savedCount={savedJobs.length}
          isLoading={isLoading}
          onSelectTab={(tab) => {
            setActiveTab(tab);
            setVisibleLimit(PAGE_SIZE);
            const nextList =
              tab === 'pakistan'
                ? visiblePakistanJobs
                : tab === 'remote'
                  ? visibleRemoteJobs
                  : savedJobs;
            setSelectedJobId(nextList.length > 0 ? getStableJobId(nextList[0]) : null);
          }}
          onResetAll={() => void handleResetAll()}
        />

        <main className="mx-auto w-full max-w-7xl flex-1 space-y-[var(--space-5)] px-[var(--space-4)] py-[var(--space-6)] sm:px-[var(--space-6)] lg:px-[var(--space-8)]">
          {isLaunchpadPhase ? (
            <Launchpad
              searchBar={searchBarNode}
              onQuickLaunch={handleQuickLaunch}
            />
          ) : (
            <>
              {searchBarNode}

              {(hasSearched || isLoading) && (
                <KpiStrip
                  isLoading={isLoading}
                  activeDateWindow={activeDateWindow}
                  pakistanJobs={visiblePakistanJobs}
                  remoteJobs={visibleRemoteJobs}
                />
              )}

              <div className="flex flex-col gap-[var(--space-5)] lg:flex-row lg:items-start">
                {activeTab !== 'saved' && (
                  <LeftSidebar
                    hasSearched={hasSearched}
                    isRefining={isRefining}
                    locationMode={filters.locationMode}
                    selectedJobTypes={filters.jobTypes}
                    appliedRefinements={appliedRefinements}
                    onLocationModeChange={handleLocationModeChange}
                    onToggleJobType={handleToggleJobType}
                    onApplyRefinement={handleApplyRefinement}
                    onResetRefinements={() => void handleResetRefinements()}
                    onResetFilters={handleResetSidebarFilters}
                  />
                )}

                <section
                  id={`panel-${activeTab}`}
                  role="tabpanel"
                  aria-labelledby={`tab-${activeTab}`}
                  className="min-w-0 flex-1 space-y-[var(--space-4)]"
                >
                  {isLoading ? (
                    <LoadingState />
                  ) : errorMessage ? (
                    <ErrorState message={errorMessage} onRetry={handleRetry} />
                  ) : activeJobs.length === 0 ? (
                    <EmptyState
                      mode={activeTab === 'saved' ? 'saved' : 'no_results'}
                      tabLabel={activeTabLabel}
                      hasActiveRefinements={appliedRefinements.length > 0}
                      onClearRefinements={() => void handleResetRefinements()}
                      onResetSearch={() => void handleResetAll()}
                    />
                  ) : (
                    <>
                      <div className="grid grid-cols-1 gap-[var(--space-4)] md:grid-cols-2 xl:grid-cols-3">
                        <AnimatePresence mode="popLayout">
                          {displayedJobs.map((job, index) => {
                            const stableId = getStableJobId(job);
                            return (
                              <JobCard
                                key={getJobKey(job, index)}
                                job={job}
                                index={index}
                                isSelected={stableId === effectiveSelectedId}
                                isSaved={savedJobIdSet.has(stableId)}
                                onSelect={() => setSelectedJobId(stableId)}
                                onToggleSave={() => handleToggleSaveJob(job)}
                              />
                            );
                          })}
                        </AnimatePresence>
                      </div>

                      {hasMoreJobs && (
                        <div className="flex justify-center pt-[var(--space-2)]">
                          <Button
                            variant="quiet"
                            onClick={() => setVisibleLimit((prev) => prev + PAGE_SIZE)}
                          >
                            Show more ({activeJobs.length - visibleLimit} remaining)
                          </Button>
                        </div>
                      )}
                    </>
                  )}
                </section>
              </div>
            </>
          )}
        </main>

        <Footer />
      </div>
    </MotionConfig>
  );
}

export default App;
