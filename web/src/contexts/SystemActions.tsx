import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { ActionStatusResponse } from "@/lib/api";
import { Toast } from "@/components/Toast";
import { useI18n } from "@/i18n";
import {
  SystemActionsContext,
  type SystemAction,
} from "./system-actions-context";

const ACTION_NAMES: Record<SystemAction, string> = {
  restart: "gateway-restart",
  update: "hermes-update",
};

const ACTION_POLL_MS = 1500;
const MAX_ACTION_POLL_ERRORS = 6;

export function SystemActionsProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [pendingAction, setPendingAction] = useState<SystemAction | null>(null);
  const [activeAction, setActiveAction] = useState<SystemAction | null>(null);
  const [actionStatus, setActionStatus] = useState<ActionStatusResponse | null>(
    null,
  );
  const [toast, setToast] = useState<ToastState | null>(null);
  const { t } = useI18n();

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    if (!activeAction) return;
    const name = ACTION_NAMES[activeAction];
    let cancelled = false;
    let pollErrors = 0;

    const finish = (resp: ActionStatusResponse) => {
      setActionStatus(resp);
      const ok = resp.exit_code === 0;
      setToast({
        type: ok ? "success" : "error",
        message: ok
          ? t.status.actionFinished
          : `${t.status.actionFailed} (exit ${resp.exit_code ?? "?"})`,
      });
    };

    const poll = async () => {
      try {
        const resp = await api.getActionStatus(name);
        if (cancelled) return;
        pollErrors = 0;
        setActionStatus(resp);
        if (!resp.running) {
          finish(resp);
          return;
        }
      } catch {
        pollErrors += 1;
        if (activeAction === "restart") {
          try {
            const status = await api.getStatus();
            if (cancelled) return;
            if (status.gateway_running && status.gateway_state !== "startup_failed") {
              finish({
                name,
                running: false,
                exit_code: 0,
                pid: status.gateway_pid,
                lines: [],
              });
              return;
            }
          } catch {
            // Keep the original action polling retry behavior below.
          }
        }
        if (pollErrors >= MAX_ACTION_POLL_ERRORS) {
          finish({
            name,
            running: false,
            exit_code: null,
            pid: null,
            lines: [],
          });
          return;
        }
      }
      if (!cancelled) setTimeout(poll, ACTION_POLL_MS);
    };

    poll();
    return () => {
      cancelled = true;
    };
  }, [activeAction, t.status.actionFinished, t.status.actionFailed]);

  const runAction = useCallback(
    async (action: SystemAction) => {
      setPendingAction(action);
      setActionStatus(null);
      try {
        if (action === "restart") {
          await api.restartGateway();
        } else {
          await api.updateHermes();
        }
        setActiveAction(action);
      } catch (err) {
        const detail = err instanceof Error ? err.message : String(err);
        setToast({
          type: "error",
          message: `${t.status.actionFailed}: ${detail}`,
        });
      } finally {
        setPendingAction(null);
      }
    },
    [t.status.actionFailed],
  );

  const dismissLog = useCallback(() => {
    setActiveAction(null);
    setActionStatus(null);
  }, []);

  const isRunning = activeAction !== null && actionStatus?.running !== false;
  const isBusy = pendingAction !== null || isRunning;

  return (
    <SystemActionsContext.Provider
      value={{
        actionStatus,
        activeAction,
        dismissLog,
        isBusy,
        isRunning,
        pendingAction,
        runAction,
      }}
    >
      {children}
      <Toast toast={toast} />
    </SystemActionsContext.Provider>
  );
}

interface ToastState {
  message: string;
  type: "success" | "error";
}
