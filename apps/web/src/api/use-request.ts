"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "./client";

interface Request<T> {
  /** The latest answer. While a new one loads, this is still the previous one. */
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  retry: () => void;
}

/**
 * Load again whenever `key` changes, and drop answers to older requests. A null key loads
 * nothing. Answers are held in this component only and go away with it.
 */
export function useRequest<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): Request<T> {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{ id: string | null; data?: T; error?: ApiError }>({ id: null });
  const latest = useRef(load);
  const id = key === null ? null : `${attempt}:${key}`;

  useEffect(() => {
    latest.current = load;
  });

  useEffect(() => {
    if (id === null) return;
    const controller = new AbortController();
    latest.current(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ id, data });
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const known = error instanceof ApiError
          ? error : new ApiError("unknown", "Something went wrong.");
        setState((previous) => ({ id, data: previous.data, error: known }));
      },
    );
    return () => controller.abort();
  }, [id]);

  const settled = state.id === id;
  return {
    data: id === null ? undefined : state.data,
    error: settled ? state.error : undefined,
    loading: id !== null && !settled,
    retry: useCallback(() => setAttempt((count) => count + 1), []),
  };
}
