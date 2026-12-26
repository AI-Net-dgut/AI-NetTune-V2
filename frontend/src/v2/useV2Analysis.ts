import { useCallback, useEffect, useRef, useState } from "react";
import type { QueryScope } from "../types/backend";
import { record } from "../history/store";
import { analyzeV2, V2RequestError, type V2RequestFailureKind } from "./api";
import type { V2Response } from "./contract";

export interface V2AnalysisView {
  pending: boolean;
  error: string;
  result: V2Response | null;
  question: string;
  window: QueryScope | null;
  requestId: number;
}

export type AnalysisMode = "v1" | "v2";

export type V2SubmitOutcome =
  | { status: "completed"; response: V2Response }
  | { status: "failed"; error: string; errorKind: V2RequestFailureKind }
  | { status: "cancelled"; error: string };

const EMPTY: V2AnalysisView = {
  pending: false,
  error: "",
  result: null,
  question: "",
  window: null,
  requestId: 0,
};

export function useV2Analysis() {
  const [state, setState] = useState<V2AnalysisView>(EMPTY);
  const controllerRef = useRef<AbortController | null>(null);
  const revision = useRef(0);

  useEffect(() => () => {
    revision.current++;
    controllerRef.current?.abort();
  }, []);

  const reset = useCallback(() => {
    revision.current++;
    controllerRef.current?.abort();
    controllerRef.current = null;
    setState(EMPTY);
  }, []);

  const submit = useCallback(async (message: string, scope: QueryScope): Promise<V2SubmitOutcome> => {
    const token = ++revision.current;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setState(previous => ({
      pending: true,
      error: "",
      result: null,
      question: message,
      window: { ...scope },
      requestId: previous.requestId + 1,
    }));
    const recordId = record({
      role: "question",
      kind: "analysis",
      question: message.trim(),
      scope: { ...scope },
      analysisTime: scope.end,
      mode: "v2",
      status: "pending",
      payload: { v2: true },
    });
    try {
      const response = await analyzeV2(message, scope.start, scope.end, controller.signal);
      record({
        id: recordId || undefined,
        role: "question",
        kind: "analysis",
        question: message.trim(),
        scope: { ...scope },
        analysisTime: scope.end,
        mode: "v2",
        status: "completed",
        payload: { v2: true, response },
      });
      if (revision.current !== token) return { status: "cancelled", error: "深度分析请求已取消。" };
      setState(previous => ({ ...previous, pending: false, result: response }));
      return { status: "completed", response };
    } catch (reason) {
      const requestError = reason instanceof V2RequestError ? reason : null;
      const error = requestError
        ? requestError.message
        : reason instanceof Error ? reason.message : "深度分析请求失败，请稍后重试。";
      const errorKind: V2RequestFailureKind = requestError?.kind
        ?? (reason instanceof DOMException && reason.name === "AbortError" ? "cancelled" : "unknown");
      const cancelled = controller.signal.aborted || errorKind === "cancelled";
      record({
        id: recordId || undefined,
        role: "question",
        kind: "analysis",
        question: message.trim(),
        scope: { ...scope },
        analysisTime: scope.end,
        mode: "v2",
        status: cancelled ? "cancelled" : "failed",
        payload: { v2: true, error },
      });
      if (revision.current !== token) return { status: "cancelled", error };
      setState(previous => ({ ...previous, pending: false, error }));
      return cancelled
        ? { status: "cancelled", error }
        : { status: "failed", error, errorKind };
    } finally {
      if (revision.current === token && controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  }, []);

  return { ...state, submit, reset };
}
