import type {
  ApiErrorBody,
  DatePostedOption,
  JobListing,
  QuotaStatus,
  SearchFilters,
  SearchResultsPayload,
} from '../types/job';

const DEFAULT_API_BASE = 'http://127.0.0.1:8000';

function getApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  return (configured || DEFAULT_API_BASE).replace(/\/$/, '');
}

export class ApiRequestError extends Error {
  status: number;
  code?: string;
  quota?: QuotaStatus;

  constructor(
    message: string,
    status: number,
    code?: string,
    quota?: QuotaStatus
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.code = code;
    this.quota = quota;
  }
}

interface RawSearchResponse {
  session_id: string;
  date_posted: DatePostedOption;
  pakistan_jobs: JobListing[];
  remote_jobs: JobListing[];
  meta?: {
    quota?: QuotaStatus;
  };
}

async function parseErrorResponse(response: Response): Promise<ApiRequestError> {
  try {
    const body = (await response.json()) as ApiErrorBody;
    if (body?.message) {
      return new ApiRequestError(
        body.message,
        response.status,
        body.code,
        body.quota
      );
    }
  } catch {
    // Ignore non-JSON error body
  }
  return new ApiRequestError(
    `Request failed with HTTP ${response.status}.`,
    response.status
  );
}

export async function fetchQuotaApi(options?: {
  signal?: AbortSignal;
}): Promise<QuotaStatus> {
  const response = await fetch(`${getApiBaseUrl()}/api/quota`, {
    method: 'GET',
    credentials: 'include',
    signal: options?.signal,
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as QuotaStatus;
}

export async function searchJobsApi(
  filters: SearchFilters,
  sessionId: string | null,
  options?: { signal?: AbortSignal }
): Promise<SearchResultsPayload> {
  const response = await fetch(`${getApiBaseUrl()}/api/search`, {
    method: 'POST',
    credentials: 'include',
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
    quota: data.meta?.quota,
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
    credentials: 'include',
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
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const data = (await response.json()) as { session_id?: string };
  return data.session_id ?? null;
}

export async function unlockOwnerApi(
  passkey: string
): Promise<{ unlimited: boolean }> {
  const response = await fetch(`${getApiBaseUrl()}/api/owner/unlock`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ passkey }),
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as { unlimited: boolean };
}

export async function logoutOwnerApi(): Promise<{ unlimited: boolean }> {
  const response = await fetch(`${getApiBaseUrl()}/api/owner/logout`, {
    method: 'POST',
    credentials: 'include',
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as { unlimited: boolean };
}
