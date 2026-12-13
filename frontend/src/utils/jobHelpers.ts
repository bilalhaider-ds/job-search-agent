import type { JobListing } from '../types/job';

export function isSafeHttpUrl(rawUrl: string): boolean {
  const trimmed = rawUrl.trim();
  if (!trimmed) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export function getStableJobId(job: JobListing): string {
  if (isSafeHttpUrl(job.apply_link)) {
    return job.apply_link.trim();
  }
  return `${job.job_title}::${job.company_name}::${job.location}::${job.posted_time}`;
}

export function getJobKey(job: JobListing, index: number): string {
  return `${getStableJobId(job)}::${index}`;
}

export function getCompanyInitials(companyName: string): string {
  const cleaned = companyName.trim();
  if (!cleaned || cleaned.toLowerCase() === 'not specified') return 'CO';
  const words = cleaned.split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

export function formatShortWorkMode(workMode: string): string {
  const lower = workMode.trim().toLowerCase();
  if (!lower || lower === 'not specified') return 'Unspecified';
  if (lower.includes('remote')) return 'Remote';
  if (lower.includes('hybrid') || lower.includes('on-site') || lower.includes('onsite')) {
    return 'Hybrid / On-site';
  }
  return workMode.trim();
}

export function formatShortJobType(jobType: string): string {
  const upper = jobType.trim().toUpperCase();
  if (!upper || upper === 'NOT SPECIFIED') return 'Unspecified';
  if (upper.includes('FULLTIME') || upper.includes('FULL-TIME')) return 'Full-time';
  if (upper.includes('CONTRACT')) return 'Contract';
  if (upper.includes('PARTTIME') || upper.includes('PART-TIME')) return 'Part-time';
  if (upper.includes('INTERN')) return 'Intern';
  return jobType.trim();
}

export function isSalaryDisclosed(salary: string): boolean {
  const trimmed = salary.trim();
  return trimmed.length > 0 && trimmed.toLowerCase() !== 'not specified';
}

function compactNumberToken(raw: string): string {
  const numeric = Number(raw.replace(/,/g, ''));
  if (!Number.isFinite(numeric)) return raw;
  if (numeric >= 1000 && numeric % 1000 === 0) {
    return `${numeric / 1000}k`;
  }
  if (numeric >= 1000) {
    return `${Math.round(numeric / 100) / 10}k`;
  }
  return String(numeric);
}

export function formatCompactSalary(salary: string): { text: string; disclosed: boolean } {
  const trimmed = salary.trim();
  if (!isSalaryDisclosed(trimmed)) {
    return { text: 'Salary not listed', disclosed: false };
  }

  let formatted = trimmed
    .replace(/\b(\d{1,3}(?:,\d{3})+|\d{4,})\b/g, (match) => compactNumberToken(match))
    .replace(/\s*-\s*/g, ' – ')
    .replace(/\/?\s*\bMONTH\b/i, ' / mo')
    .replace(/\/?\s*\bYEAR\b/i, ' / yr')
    .replace(/\/?\s*\bHOUR\b/i, ' / hr')
    .replace(/\/{2,}/g, '/')
    .replace(/\s+/g, ' ')
    .trim();

  formatted = formatted.replace(/\s+\/\s+/g, ' / ');
  return { text: formatted, disclosed: true };
}
