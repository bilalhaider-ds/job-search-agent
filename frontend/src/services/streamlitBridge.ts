import type { DatePostedOption, JobListing, QuotaStatus } from '../types/job';

export interface StreamlitActionResult {
  reqId: string;
  ok: boolean;
  action: string;
  code?: string;
  message?: string;
  datePosted?: DatePostedOption;
  pakistanJobs?: JobListing[];
  remoteJobs?: JobListing[];
  quota?: QuotaStatus;
  hasMore?: boolean;
  unlimited?: boolean;
}

export interface StreamlitHostState {
  quota: QuotaStatus;
  hasSearched: boolean;
  datePosted: DatePostedOption;
  pakistanJobs: JobListing[];
  remoteJobs: JobListing[];
  hasMore?: boolean;
  lastResult?: StreamlitActionResult | null;
}

interface StreamlitRenderMessage {
  type?: string;
  args?: {
    state?: StreamlitHostState;
  };
}

interface PendingRequest {
  resolve: (result: StreamlitActionResult) => void;
  reject: (error: Error) => void;
  timeoutId: number;
}

type StateListener = (state: StreamlitHostState) => void;

const pendingRequests = new Map<string, PendingRequest>();
const stateListeners = new Set<StateListener>();
let listenerInitialized = false;
let latestHostState: StreamlitHostState | null = null;
let readySent = false;
let lastFrameHeight = 0;

export function isStreamlitEmbedded(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    if (window === window.parent) return false;
    const params = new URLSearchParams(window.location.search);
    return params.has('streamlitUrl');
  } catch {
    return false;
  }
}

function handleWindowMessage(event: MessageEvent<StreamlitRenderMessage>) {
  const data = event.data;
  if (!data || typeof data !== 'object') return;
  if (data.type !== 'streamlit:render') return;

  const hostState = data.args?.state;
  if (!hostState) return;

  latestHostState = hostState;
  for (const listener of stateListeners) {
    listener(hostState);
  }

  const result = hostState.lastResult;
  if (result?.reqId && pendingRequests.has(result.reqId)) {
    const pending = pendingRequests.get(result.reqId)!;
    pendingRequests.delete(result.reqId);
    window.clearTimeout(pending.timeoutId);
    pending.resolve(result);
  }
}

export function initStreamlitBridge(onState: StateListener): () => void {
  if (!listenerInitialized && typeof window !== 'undefined') {
    window.addEventListener('message', handleWindowMessage);
    listenerInitialized = true;
  }

  stateListeners.add(onState);
  if (latestHostState) {
    onState(latestHostState);
  }

  if (!readySent && typeof window !== 'undefined') {
    window.parent.postMessage(
      {
        isStreamlitMessage: true,
        type: 'streamlit:componentReady',
        apiVersion: 1,
      },
      '*'
    );
    readySent = true;
  }

  return () => {
    stateListeners.delete(onState);
  };
}

export function publishStreamlitFrameHeight(height: number): void {
  if (typeof window === 'undefined' || !isStreamlitEmbedded()) return;
  const rounded = Math.max(760, Math.ceil(height));
  if (Math.abs(rounded - lastFrameHeight) < 2) return;
  lastFrameHeight = rounded;
  window.parent.postMessage(
    {
      isStreamlitMessage: true,
      type: 'streamlit:setFrameHeight',
      height: rounded,
    },
    '*'
  );
}

export function getParentViewportHeight(): number {
  if (typeof window === 'undefined') return 780;
  try {
    const parentHeight = window.parent?.innerHeight;
    if (typeof parentHeight === 'number' && Number.isFinite(parentHeight) && parentHeight > 300) {
      return parentHeight;
    }
  } catch {
    // Ignore cross-origin viewport access errors
  }
  return 780;
}

export function getParentScrollMetrics(): { scrollY: number; viewportHeight: number } {
  if (typeof window === 'undefined') {
    return { scrollY: 0, viewportHeight: 780 };
  }
  try {
    const sy = typeof window.parent?.scrollY === 'number' ? window.parent.scrollY : 0;
    const vh = getParentViewportHeight();
    return { scrollY: Math.max(0, sy), viewportHeight: vh };
  } catch {
    return { scrollY: 0, viewportHeight: 780 };
  }
}

export function dispatchStreamlitAction(
  action: string,
  payload: Record<string, unknown> = {}
): Promise<StreamlitActionResult> {
  const reqId =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

  return new Promise<StreamlitActionResult>((resolve, reject) => {
    const timeoutId = window.setTimeout(() => {
      if (pendingRequests.has(reqId)) {
        pendingRequests.delete(reqId);
        reject(new Error('Request timed out waiting for server response. Please retry.'));
      }
    }, 110000);

    pendingRequests.set(reqId, { resolve, reject, timeoutId });

    window.parent.postMessage(
      {
        isStreamlitMessage: true,
        type: 'streamlit:setComponentValue',
        value: {
          reqId,
          action,
          payload,
        },
        dataType: 'json',
      },
      '*'
    );
  });
}
