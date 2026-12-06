"use client";

import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { useApi } from "@/components/SessionProvider";
import {
  eventsUrl,
  initialRunViewState,
  parseEventData,
  parseEventId,
  reconnectDelay,
  runViewReducer,
  type RunViewAction,
  type RunViewState,
} from "@/lib/runEvents";
import type { RunDetail } from "@/lib/types";

const EVENT_KINDS = ["log", "step", "run"] as const;

export interface RunStream {
  state: RunViewState;
  error: unknown;
  dispatch: (action: RunViewAction) => void;
  refresh: () => Promise<void>;
}

/**
 * 실행 상세를 불러오고 SSE(GET /api/runs/{id}/events)를 붙인다.
 * 브라우저가 다시 붙을 때는 Last-Event-ID를 보낸다. 스트림이 아예 닫히면(서버 재시작·오류)
 * `?after=<마지막 id>`로 새로 붙는다(1초부터 두 배, 30초까지). `end`를 받으면 닫는다.
 */
export function useRunStream(runId: string): RunStream {
  const api = useApi();
  const [state, dispatch] = useReducer(runViewReducer, initialRunViewState);
  const [error, setError] = useState<unknown>(null);
  const lastIdRef = useRef(0);
  const endedRef = useRef(false);

  useEffect(() => {
    lastIdRef.current = state.lastEventId;
    endedRef.current = state.stream === "ended";
  }, [state.lastEventId, state.stream]);

  const refresh = useCallback(async () => {
    try {
      const run = await api.get<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`);
      setError(null);
      dispatch({ type: "loaded", run });
    } catch (err) {
      setError(err);
    }
  }, [api, runId]);

  useEffect(() => {
    let alive = true;
    let source: EventSource | null = null;
    let timer: number | null = null;
    let attempt = 0;

    const connect = () => {
      if (!alive || endedRef.current) return;
      dispatch({ type: "stream", status: attempt === 0 ? "connecting" : "reconnecting" });
      const es = new EventSource(eventsUrl(runId, lastIdRef.current));
      source = es;
      es.onopen = () => {
        attempt = 0;
        dispatch({ type: "stream", status: "open" });
      };
      for (const kind of EVENT_KINDS) {
        es.addEventListener(kind, (event) => {
          const message = event as MessageEvent<string>;
          const id = parseEventId(message.lastEventId);
          if (id !== null) lastIdRef.current = Math.max(lastIdRef.current, id);
          dispatch({ type: "sse", event: kind, data: parseEventData(message.data), id });
        });
      }
      es.addEventListener("end", (event) => {
        const message = event as MessageEvent<string>;
        endedRef.current = true;
        es.close();
        dispatch({ type: "sse", event: "end", data: parseEventData(message.data), id: null });
      });
      es.onerror = () => {
        if (!alive || endedRef.current) return;
        if (es.readyState === EventSource.CLOSED) {
          // 브라우저가 포기했다(서버 오류 응답 등): 상세를 다시 읽고(세션 만료면 안내 화면) 잠시 뒤 새로 붙는다
          es.close();
          dispatch({ type: "stream", status: "reconnecting" });
          const delay = reconnectDelay(attempt);
          attempt += 1;
          void refresh();
          timer = window.setTimeout(connect, delay);
        } else {
          dispatch({ type: "stream", status: "reconnecting" });
        }
      };
    };

    void (async () => {
      try {
        const run = await api.get<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`);
        if (!alive) return;
        dispatch({ type: "loaded", run });
        // 이미 끝난 실행도 처음부터 이벤트(로그)를 다시 받는다. 서버가 end를 보내고 닫는다.
        connect();
      } catch (err) {
        if (alive) setError(err);
      }
    })();

    return () => {
      alive = false;
      if (timer !== null) window.clearTimeout(timer);
      source?.close();
    };
  }, [api, runId, refresh]);

  return { state, error, dispatch, refresh };
}
