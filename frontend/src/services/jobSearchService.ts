import type {
  ApiErrorBody,
  DatePostedOption,
  JobListing,
  QuotaStatus,
  SearchFilters,
  SearchResultsPayload,
} from '../types/job';
import {
  dispatchStreamlitAction,
  isStreamlitEmbedded,
} from './streamlitBridge';

const DEFAULT_API_BASE = 'http://127.0.0.1:8000';

function getApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  if (configured) {
    return configured.replace(/\/$/, '');
  }
  if (typeof window !== 'undefined' && window.location.hostname) {
    return `${window.location.protocol}//${window.location.hostname}:8000`;
  }
  return DEFAULT_API_BASE;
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
    has_more?: boolean;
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

function statusFromCode(code?: string): number {
  if (!code) return 500;
  if (code.includes('QUOTA') || code.includes('RATE_LIMITED')) return 429;
  if (code === 'INVALID_PASSKEY') return 401;
  if (code.includes('MISSING') || code.includes('INVALID')) return 400;
  if (code.includes('CONFIG')) return 503;
  return 502;
}

export async function fetchQuotaApi(options?: {
  signal?: AbortSignal;
}): Promise<QuotaStatus> {
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('quota');
    if (options?.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    if (!res.ok || !res.quota) {
      throw new ApiRequestError(
        res.message || 'Unable to load quota status.',
        statusFromCode(res.code),
        res.code,
        res.quota
      );
    }
    return res.quota;
  }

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
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('search', {
      query: filters.query.trim(),
      city: filters.locationMode === 'remote_only' ? null : filters.city.trim() || null,
      date_posted: filters.datePosted,
      job_types: filters.jobTypes,
      location_mode: filters.locationMode,
    });
    if (options?.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    if (!res.ok) {
      throw new ApiRequestError(
        res.message || 'Unable to complete the job search. Please retry.',
        statusFromCode(res.code),
        res.code,
        res.quota
      );
    }
    return {
      sessionId: 'streamlit',
      datePosted: res.datePosted || filters.datePosted,
      pakistanJobs: Array.isArray(res.pakistanJobs) ? res.pakistanJobs : [],
      remoteJobs: Array.isArray(res.remoteJobs) ? res.remoteJobs : [],
      quota: res.quota,
      hasMore: Boolean(res.hasMore),
    };
  }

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
    hasMore: Boolean(data.meta?.has_more),
  };
}

export async function loadMoreJobsApi(
  sessionId: string | null,
  options?: { signal?: AbortSignal }
): Promise<SearchResultsPayload> {
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('load_more');
    if (options?.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    if (!res.ok) {
      throw new ApiRequestError(
        res.message || 'Unable to load more listings.',
        statusFromCode(res.code),
        res.code,
        res.quota
      );
    }
    return {
      sessionId: 'streamlit',
      datePosted: res.datePosted || 'week',
      pakistanJobs: Array.isArray(res.pakistanJobs) ? res.pakistanJobs : [],
      remoteJobs: Array.isArray(res.remoteJobs) ? res.remoteJobs : [],
      hasMore: Boolean(res.hasMore),
    };
  }

  const response = await fetch(`${getApiBaseUrl()}/api/search/more`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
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
    hasMore: Boolean(data.meta?.has_more),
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
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('refine', {
      instruction: params.instruction?.trim() ?? '',
      reset_filters: Boolean(params.resetFilters),
    });
    if (options?.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    if (!res.ok) {
      throw new ApiRequestError(
        res.message || 'Unable to apply refinement.',
        statusFromCode(res.code),
        res.code,
        res.quota
      );
    }
    return {
      sessionId: 'streamlit',
      datePosted: res.datePosted || 'week',
      pakistanJobs: Array.isArray(res.pakistanJobs) ? res.pakistanJobs : [],
      remoteJobs: Array.isArray(res.remoteJobs) ? res.remoteJobs : [],
    };
  }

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
  if (isStreamlitEmbedded()) {
    await dispatchStreamlitAction('reset_all');
    return 'streamlit';
  }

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
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('unlock', { passkey });
    if (!res.ok) {
      throw new ApiRequestError(
        res.message || 'Unable to verify owner passkey.',
        statusFromCode(res.code),
        res.code,
        res.quota
      );
    }
    return { unlimited: Boolean(res.unlimited ?? true) };
  }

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
  if (isStreamlitEmbedded()) {
    const res = await dispatchStreamlitAction('logout');
    if (!res.ok) {
      throw new ApiRequestError(
        res.message || 'Unable to sign out.',
        statusFromCode(res.code),
        res.code
      );
    }
    return { unlimited: Boolean(res.unlimited ?? false) };
  }

  const response = await fetch(`${getApiBaseUrl()}/api/owner/logout`, {
    method: 'POST',
    credentials: 'include',
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as { unlimited: boolean };
}
