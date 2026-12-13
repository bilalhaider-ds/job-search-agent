import { motion, useReducedMotion } from 'framer-motion';
import { AlertCircle, Lock, X } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  getParentScrollMetrics,
  isStreamlitEmbedded,
} from '../services/streamlitBridge';
import { Button } from './ui/Button';
import { Card } from './ui/Card';

interface OwnerUnlockModalProps {
  onClose: () => void;
  onUnlock: (passkey: string) => Promise<void>;
}

export function OwnerUnlockModal({ onClose, onUnlock }: OwnerUnlockModalProps) {
  const prefersReducedMotion = useReducedMotion();
  const [passkey, setPasskey] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [embedTopPadding] = useState<number | null>(() => {
    if (!isStreamlitEmbedded()) return null;
    const { scrollY, viewportHeight } = getParentScrollMetrics();
    return scrollY > 40 ? Math.max(24, scrollY + Math.round(viewportHeight * 0.18)) : null;
  });
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => inputRef.current?.focus(), 20);
    function handleEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setPasskey('');
        setError(null);
        onClose();
      }
    }
    window.addEventListener('keydown', handleEscape);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', handleEscape);
    };
  }, [onClose]);

  function handleClose() {
    setPasskey('');
    setError(null);
    onClose();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!passkey.trim()) {
      setError('Enter your owner passkey.');
      return;
    }
    setError(null);
    setIsSubmitting(true);
    try {
      await onUnlock(passkey);
      setPasskey('');
      onClose();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to verify owner passkey.'
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
      style={
        embedTopPadding !== null
          ? {
              backgroundColor: 'var(--color-surface-backdrop)',
              paddingTop: `${embedTopPadding}px`,
            }
          : {
              backgroundColor: 'var(--color-surface-backdrop)',
            }
      }
      className={`fixed inset-0 z-50 flex justify-center px-[var(--space-4)] ${
        embedTopPadding !== null ? 'items-start' : 'items-center'
      }`}
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <motion.div
        initial={
          prefersReducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97, y: 6 }
        }
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={
          prefersReducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97, y: 6 }
        }
        transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
        className="w-full max-w-sm"
      >
        <Card
          as="div"
          role="dialog"
          aria-modal="true"
          aria-labelledby="owner-unlock-title"
          className="w-full p-[var(--space-6)] shadow-[var(--shadow-elevated)]"
        >
          <div className="flex items-start justify-between gap-[var(--space-3)]">
            <div className="flex items-center gap-[var(--space-2)]">
              <div className="flex h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-[var(--color-border-subtle)] bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]">
                <Lock className="h-4 w-4" aria-hidden="true" />
              </div>
              <h2
                id="owner-unlock-title"
                className="text-[length:var(--type-title)] font-bold text-[var(--color-text-primary)]"
              >
                Owner Unlock
              </h2>
            </div>

            <button
              type="button"
              onClick={handleClose}
              aria-label="Close owner unlock dialog"
              className="rounded-[var(--radius-sm)] p-1 text-[var(--color-text-muted)] transition-opacity duration-150 hover:text-[var(--color-text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <p className="mt-[var(--space-2)] text-[length:var(--type-meta)] text-[var(--color-text-muted)]">
            Enter the server passkey to enable unlimited daily searches for this browser session.
          </p>

          <form onSubmit={handleSubmit} noValidate className="mt-[var(--space-4)] space-y-[var(--space-3)]">
            <div>
              <label
                htmlFor="owner-passkey-input"
                className="mb-[var(--space-1)] block text-[length:var(--type-meta)] font-semibold text-[var(--color-text-primary)]"
              >
                Passkey
              </label>
              <input
                ref={inputRef}
                id="owner-passkey-input"
                name="passkey"
                type="password"
                autoComplete="current-password"
                value={passkey}
                onChange={(e) => {
                  setPasskey(e.target.value);
                  if (error) setError(null);
                }}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? 'owner-passkey-error' : undefined}
                placeholder="Enter passkey"
                className={`w-full rounded-[var(--radius-sm)] border bg-[var(--color-surface-card)] px-[var(--space-3)] py-[var(--space-2)] text-base sm:text-[length:var(--type-body)] text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)] ${
                  error
                    ? 'border-[var(--color-status-danger)]'
                    : 'border-[var(--color-border-subtle)]'
                }`}
              />
              {error && (
                <p
                  id="owner-passkey-error"
                  role="alert"
                  className="mt-[var(--space-1)] flex items-center gap-1.5 text-[length:var(--type-meta)] font-medium text-[var(--color-status-danger)]"
                >
                  <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{error}</span>
                </p>
              )}
            </div>

            <div className="flex items-center justify-end gap-[var(--space-2)] pt-[var(--space-1)]">
              <Button variant="quiet" onClick={handleClose} disabled={isSubmitting}>
                Cancel
              </Button>
              <Button type="submit" disabled={isSubmitting}>
                {isSubmitting ? 'Unlocking...' : 'Unlock'}
              </Button>
            </div>
          </form>
        </Card>
      </motion.div>
    </motion.div>
  );
}
