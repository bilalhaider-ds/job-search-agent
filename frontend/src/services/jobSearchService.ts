import type {
  ApiErrorBody,
  DatePostedOption,
  JobListing,
  SearchFilters,
  SearchResultsPayload,
} from '../types/job';

const DEFAULT_API_BASE = 'http://127.0.0.1:8000';

function getApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  return (configured || DEFAULT_API_BASE).replace(/\/$/, '');
}

interface RawSearchResponse {
  session_id: string;
  date_posted: DatePostedOption;
  pakistan_jobs: JobListing[];
  remote_jobs: JobListing[];
}

async function parseErrorResponse(response: Response): Promise<Error> {
  try {
    const body = (await response.json()) as ApiErrorBody;
    if (body?.message) {
      return new Error(body.message);
    }
  } catch {
    // Ignore non-JSON error body
  }
  return new Error(`Request failed with HTTP ${response.status}.`);
}

export async function searchJobsApi(
  filters: SearchFilters,
  sessionId: string | null,
  options?: { signal?: AbortSignal }
): Promise<SearchResultsPayload> {
  const response = await fetch(`${getApiBaseUrl()}/api/search`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId,
      query: filters.query.trim(),
      city: filters.locationMode === 'remote_only' ? null : filters.city.trim() || null,
      date_posted: filters.datePosted,
      job_types: filters.jobTypes,
      location_mode: filters.locationMode,
    }),
    signal: options?.signal,
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const data = (await response.json()) as RawSearchResponse;
  return {
    sessionId: data.session_id,
    datePosted: data.date_posted,
    pakistanJobs: Array.isArray(data.pakistan_jobs) ? data.pakistan_jobs : [],
    remoteJobs: Array.isArray(data.remote_jobs) ? data.remote_jobs : [],
  };
}

export async function refineJobsApi(
  params: {
    sessionId: string;
    instruction?: string;
    resetFilters?: boolean;
  },
  options?: { signal?: AbortSignal }
): Promise<SearchResultsPayload> {
  const response = await fetch(`${getApiBaseUrl()}/api/refine`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: params.sessionId,
      instruction: params.instruction?.trim() ?? '',
      reset_filters: Boolean(params.resetFilters),
    }),
    signal: options?.signal,
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const data = (await response.json()) as RawSearchResponse;
  return {
    sessionId: data.session_id,
    datePosted: data.date_posted,
    pakistanJobs: Array.isArray(data.pakistan_jobs) ? data.pakistan_jobs : [],
    remoteJobs: Array.isArray(data.remote_jobs) ? data.remote_jobs : [],
  };
}

export async function resetSessionApi(sessionId: string | null): Promise<string | null> {
  const response = await fetch(`${getApiBaseUrl()}/api/reset`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const data = (await response.json()) as { session_id?: string };
  return data.session_id ?? null;
}
