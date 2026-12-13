import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { SlidersHorizontal } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Footer } from './components/Footer';
import { Header, type ThemeMode } from './components/Header';
import { JobCard } from './components/JobCard';
import { KpiStrip } from './components/KpiStrip';
import { Launchpad } from './components/Launchpad';
import { LeftSidebar } from './components/LeftSidebar';
import { OwnerUnlockModal } from './components/OwnerUnlockModal';
import { SearchFilterBar } from './components/SearchFilterBar';
import { EmptyState, ErrorState, LoadingState } from './components/StateViews';
import { Button } from './components/ui/Button';
import {
  ApiRequestError,
  fetchQuotaApi,
  loadMoreJobsApi,
  logoutOwnerApi,
  refineJobsApi,
  resetSessionApi,
  searchJobsApi,
  unlockOwnerApi,
} from './services/jobSearchService';
import {
  getParentViewportHeight,
  initStreamlitBridge,
  isStreamlitEmbedded,
  publishStreamlitFrameHeight,
} from './services/streamlitBridge';
import type {
  DatePostedOption,
  JobListing,
  JobTab,
  JobTypeOption,
  LocationMode,
  QuotaStatus,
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

const PAGE_SIZE = 10;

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
  const [sessionId, setSessionId] = useState<string | null>(() =>
    isStreamlitEmbedded() ? 'streamlit' : null
  );
  const [quota, setQuota] = useState<QuotaStatus | null>(null);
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
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [hasMoreFromServer, setHasMoreFromServer] = useState(false);
  const [isRefining, setIsRefining] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [queryError, setQueryError] = useState<string | null>(null);
  const [appliedRefinements, setAppliedRefinements] = useState<string[]>([]);
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);
  const [isOwnerModalOpen, setIsOwnerModalOpen] = useState(false);

  const abortControllerRef = useRef<AbortController | null>(null);
  const shellRef = useRef<HTMLDivElement | null>(null);
  const mainInnerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage access errors
    }
  }, [theme]);

  useEffect(() => {
    if (isStreamlitEmbedded()) {
      return initStreamlitBridge((hostState) => {
        if (hostState.quota) {
          setQuota(hostState.quota);
        }
      });
    }

    const controller = new AbortController();
    fetchQuotaApi({ signal: controller.signal })
      .then((data) => setQuota(data))
      .catch(() => {
        // Ignore abort or initial health/network unavailability
      });
    return () => controller.abort();
  }, []);

  async function runSearch(searchFilters: SearchFilters) {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsLoading(true);
    setErrorMessage(null);
    setVisibleLimit(PAGE_SIZE);

    try {
      const data = await searchJobsApi(searchFilters, sessionId, {
        signal: controller.signal,
      });
      setSessionId(data.sessionId);
      setPakistanJobs(data.pakistanJobs);
      setRemoteJobs(data.remoteJobs);
      setHasMoreFromServer(Boolean(data.hasMore));
      if (data.quota) {
        setQuota(data.quota);
      }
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
      if (err instanceof ApiRequestError && err.quota && err.code === 'DAILY_QUOTA_EXCEEDED') {
        setQuota(err.quota);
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
    handleSearchSubmit();
  }

  async function handleResetAll() {
    abortControllerRef.current?.abort();
    setIsLoading(false);
    setIsLoadingMore(false);
    setHasMoreFromServer(false);
    setIsRefining(false);
    setErrorMessage(null);
    setQueryError(null);
    setFilters(INITIAL_FILTERS);
    setPakistanJobs([]);
    setRemoteJobs([]);
    setAppliedRefinements([]);
    setMobileFiltersOpen(false);
    setHasSearched(false);
    setActiveDateWindow('week');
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

  async function handleLoadMoreFromServer() {
    if (!sessionId || isLoadingMore || !hasMoreFromServer) return;
    setIsLoadingMore(true);
    setErrorMessage(null);
    try {
      const data = await loadMoreJobsApi(sessionId);
      setPakistanJobs(data.pakistanJobs);
      setRemoteJobs(data.remoteJobs);
      setHasMoreFromServer(Boolean(data.hasMore));
      setVisibleLimit((prev) => prev + PAGE_SIZE);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : 'Unable to load additional listings.'
      );
    } finally {
      setIsLoadingMore(false);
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

  async function refreshQuota() {
    try {
      const fresh = await fetchQuotaApi();
      setQuota(fresh);
    } catch {
      // Ignore refresh failure
    }
  }

  async function handleOwnerUnlock(passkey: string) {
    await unlockOwnerApi(passkey);
    setErrorMessage(null);
    await refreshQuota();
  }

  async function handleOwnerLogout() {
    try {
      await logoutOwnerApi();
    } finally {
      await refreshQuota();
    }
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

  const activeMobileFilterCount =
    filters.jobTypes.length +
    (filters.locationMode === 'remote_only' ? 1 : 0) +
    appliedRefinements.length;

  const isQuotaExhausted =
    quota !== null && !quota.unlimited && quota.remaining === 0;

  useEffect(() => {
    if (!isStreamlitEmbedded()) return;
    let baseViewportHeight = getParentViewportHeight();

    const syncHeight = () => {
      const shell = shellRef.current;
      const mainInner = mainInnerRef.current;
      if (!shell || !mainInner) return;

      // Avoid resizing iframe while mobile soft keyboard has an input focused (Samsung Internet fix)
      const activeTag = document.activeElement?.tagName;
      const isEditingInput =
        activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT';
      if (isEditingInput) {
        return;
      }

      const currentParentHeight = getParentViewportHeight();
      if (currentParentHeight > baseViewportHeight) {
        baseViewportHeight = currentParentHeight;
      }

      const headerEl = shell.querySelector('header');
      const footerEl = shell.querySelector('footer');
      const headerH = headerEl ? headerEl.getBoundingClientRect().height : 0;
      const mainH = mainInner.scrollHeight;
      const footerH = footerEl ? footerEl.getBoundingClientRect().height : 0;
      const naturalHeight = headerH + mainH + footerH + 88;
      const targetHeight = Math.max(naturalHeight, baseViewportHeight);
      publishStreamlitFrameHeight(targetHeight);
    };

    syncHeight();
    const rafId = window.requestAnimationFrame(syncHeight);
    const resizeObserver =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(syncHeight) : null;
    if (resizeObserver && mainInnerRef.current) {
      resizeObserver.observe(mainInnerRef.current);
    }
    window.addEventListener('resize', syncHeight);
    return () => {
      window.cancelAnimationFrame(rafId);
      resizeObserver?.disconnect();
      window.removeEventListener('resize', syncHeight);
    };
  }, [
    isLaunchpadPhase,
    activeTab,
    displayedJobs.length,
    isLoading,
    isRefining,
    errorMessage,
    mobileFiltersOpen,
    isOwnerModalOpen,
    theme,
  ]);

  const searchBarNode = (
    <SearchFilterBar
      phase={isLaunchpadPhase ? 'launchpad' : 'workspace'}
      filters={filters}
      quota={quota}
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
      onOwnerLogout={() => void handleOwnerLogout()}
    />
  );

  return (
    <MotionConfig reducedMotion="user">
      <div
        ref={shellRef}
        className="bg-canvas-dots flex min-h-screen flex-col overflow-x-clip text-[var(--color-text-primary)]"
      >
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
          onGoHome={() => void handleResetAll()}
          onResetAll={() => void handleResetAll()}
        />

        <main className="mx-auto w-full max-w-7xl flex-1 px-[var(--space-3)] py-[var(--space-4)] sm:px-[var(--space-6)] sm:py-[var(--space-6)] lg:px-[var(--space-8)]">
          <div
            ref={mainInnerRef}
            className="space-y-[var(--space-4)] sm:space-y-[var(--space-5)]"
          >
            {isLaunchpadPhase ? (
            <Launchpad
              searchBar={searchBarNode}
              isQuotaExhausted={isQuotaExhausted}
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

              <div className="flex flex-col gap-[var(--space-4)] lg:flex-row lg:items-start lg:gap-[var(--space-5)]">
                {activeTab !== 'saved' && (
                  <>
                    <div className="flex items-center justify-between lg:hidden">
                      <Button
                        variant="quiet"
                        onClick={() => setMobileFiltersOpen((prev) => !prev)}
                        aria-expanded={mobileFiltersOpen}
                        aria-controls="mobile-filters-container"
                      >
                        <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
                        <span>
                          {mobileFiltersOpen ? 'Hide Filters & Refine' : 'Filters & Refine'}
                        </span>
                        {activeMobileFilterCount > 0 && (
                          <span className="font-mono-tabular rounded-[var(--radius-pill)] bg-[var(--color-accent)] px-1.5 py-0.5 text-[length:var(--type-meta)] text-[var(--color-accent-text)]">
                            {activeMobileFilterCount}
                          </span>
                        )}
                      </Button>
                    </div>

                    <div
                      id="mobile-filters-container"
                      className={mobileFiltersOpen ? 'block' : 'hidden lg:block'}
                    >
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
                    </div>
                  </>
                )}

                <section
                  id={`panel-${activeTab}`}
                  role="tabpanel"
                  aria-labelledby={`tab-${activeTab}`}
                  className="min-w-0 flex-1 space-y-[var(--space-4)]"
                >
                  <AnimatePresence mode="wait">
                    {isLoading ? (
                      <motion.div
                        key="loading-skeletons"
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                      >
                        <LoadingState />
                      </motion.div>
                    ) : (
                      <motion.div
                        key={`results-${activeTab}`}
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                        className="space-y-[var(--space-4)]"
                      >
                        {errorMessage && (
                          <ErrorState message={errorMessage} onRetry={handleRetry} />
                        )}

                        {activeJobs.length === 0 ? (
                          !errorMessage && (
                            <EmptyState
                              mode={activeTab === 'saved' ? 'saved' : 'no_results'}
                              tabLabel={activeTabLabel}
                              hasActiveRefinements={appliedRefinements.length > 0}
                              onClearRefinements={() => void handleResetRefinements()}
                              onResetSearch={() => void handleResetAll()}
                            />
                          )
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

                            {(hasMoreJobs || (hasMoreFromServer && activeTab !== 'saved')) && (
                              <div className="flex flex-wrap justify-center gap-[var(--space-2)] pt-[var(--space-2)]">
                                {hasMoreJobs ? (
                                  <Button
                                    variant="quiet"
                                    onClick={() => setVisibleLimit((prev) => prev + PAGE_SIZE)}
                                  >
                                    Show more ({activeJobs.length - visibleLimit} remaining)
                                  </Button>
                                ) : (
                                  <Button
                                    variant="quiet"
                                    disabled={isLoadingMore}
                                    onClick={() => void handleLoadMoreFromServer()}
                                  >
                                    {isLoadingMore ? 'Loading more...' : 'Load more live jobs'}
                                  </Button>
                                )}
                              </div>
                            )}
                          </>
                        )}
                      </motion.div>
                    )}
                  </AnimatePresence>
                </section>
              </div>
            </>
          )}
          </div>
        </main>

        <Footer
          isOwnerUnlimited={Boolean(quota?.unlimited)}
          onOpenOwnerUnlock={() => setIsOwnerModalOpen(true)}
          onOwnerLogout={() => void handleOwnerLogout()}
        />

        <AnimatePresence>
          {isOwnerModalOpen && (
            <OwnerUnlockModal
              onClose={() => setIsOwnerModalOpen(false)}
              onUnlock={handleOwnerUnlock}
            />
          )}
        </AnimatePresence>
      </div>
    </MotionConfig>
  );
}

export default App;
