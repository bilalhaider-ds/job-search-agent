export type JobTypeOption = 'FULLTIME' | 'CONTRACTOR' | 'PARTTIME' | 'INTERN';

export type DatePostedOption = 'today' | '3days' | 'week' | 'month' | 'all';

export type LocationMode = 'dual' | 'remote_only';

export type JobTab = 'pakistan' | 'remote' | 'saved';

export interface JobListing {
  job_title: string;
  company_name: string;
  location: string;
  work_mode: string;
  job_type: string;
  salary: string;
  posted_time: string;
  source: string;
  apply_link: string;
}

export interface QuotaStatus {
  unlimited: boolean;
  limit: number | null;
  used: number;
  remaining: number | null;
  resets_at: string | null;
}

export interface SearchFilters {
  query: string;
  jobTypes: JobTypeOption[];
  datePosted: DatePostedOption;
  locationMode: LocationMode;
  city: string;
}

export interface SearchResultsPayload {
  sessionId: string;
  datePosted: DatePostedOption;
  pakistanJobs: JobListing[];
  remoteJobs: JobListing[];
  quota?: QuotaStatus;
  hasMore?: boolean;
}

export interface ApiErrorBody {
  code?: string;
  message?: string;
  quota?: QuotaStatus;
}
