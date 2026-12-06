"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { setLeaveGuard } from "@/lib/leaveGuard";

export interface Loaded<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  reload: () => void;
  setData: (update: (current: T | null) => T | null) => void;
}

/** 불러오기. `key`가 바뀌거나 reload하면 다시 부른다. 늦게 온 이전 응답은 버린다. */
export function useLoad<T>(key: string | null, loader: () => Promise<T>): Loaded<T> {
  const [data, setDataState] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState<boolean>(key !== null);
  const [nonce, setNonce] = useState(0);
  const loaderRef = useRef(loader);
  useEffect(() => {
    loaderRef.current = loader;
  });

  useEffect(() => {
    if (key === null) return;
    let alive = true;
    void Promise.resolve()
      .then(() => {
        if (alive) setLoading(true);
        return loaderRef.current();
      })
      .then(
        (value) => {
          if (!alive) return;
          setDataState(value);
          setError(null);
          setLoading(false);
        },
        (err: unknown) => {
          if (!alive) return;
          setError(err);
          setLoading(false);
        },
      );
    return () => {
      alive = false;
    };
  }, [key, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const setData = useCallback((update: (current: T | null) => T | null) => setDataState(update), []);
  return { data, error, loading, reload, setData };
}

/** 저장하지 않은 변경이 있으면 창 닫기·새로 고침·화면 안 이동을 확인한다. */
export function useLeaveGuard(dirty: boolean, message = "저장하지 않은 변경이 있습니다. 떠날까요?"): void {
  useEffect(() => {
    if (!dirty) {
      setLeaveGuard(null);
      return;
    }
    setLeaveGuard(message);
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      setLeaveGuard(null);
    };
  }, [dirty, message]);
}

/** 일정 간격으로 부른다(탭이 보일 때만). */
export function useInterval(callback: () => void, ms: number | null): void {
  const ref = useRef(callback);
  useEffect(() => {
    ref.current = callback;
  });
  useEffect(() => {
    if (ms === null) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") ref.current();
    }, ms);
    return () => window.clearInterval(id);
  }, [ms]);
}
