import { useCallback, useEffect, useRef, useState } from "react";
import type { QueryScope } from "../types/backend";
import { analyzeV2, V2RequestError } from "./api";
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

  const submit = useCallback(async (message: string, scope: QueryScope) => {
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
    try {
      const response = await analyzeV2(message, scope.start, scope.end, controller.signal);
      if (revision.current !== token) return;
      setState(previous => ({ ...previous, pending: false, result: response }));
    } catch (reason) {
      if (revision.current !== token) return;
      const error = reason instanceof V2RequestError
        ? reason.message
        : reason instanceof Error ? reason.message : "深度分析请求失败，请稍后重试。";
      setState(previous => ({ ...previous, pending: false, error }));
    } finally {
      if (revision.current === token && controllerRef.current === controller) {
        controllerRef.current = null;
      }
    }
  }, []);

  return { ...state, submit, reset };
}
