import { useEffect, useRef, useState } from 'react';
import { buildWebSocketUrl } from '../api/client';

export function useEventStream(enabled, onEvent) {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!enabled) {
      setConnected(false);
      return undefined;
    }

    let ws = null;
    let cancelled = false;
    let retryMs = 1000;
    let retryTimer = null;
    let pingTimer = null;

    const connect = () => {
      if (cancelled) return;
      try {
        ws = new WebSocket(buildWebSocketUrl());
      } catch {
        scheduleReconnect();
        return;
      }

      ws.onopen = () => {
        if (cancelled) return;
        setConnected(true);
        retryMs = 1000;
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send('ping');
          }
        }, 20000);
      };

      ws.onmessage = (evt) => {
        try {
          const payload = JSON.parse(evt.data);
          if (payload.event !== 'pong' && onEventRef.current) {
            onEventRef.current(payload);
          }
        } catch {
          // ignore non-JSON frames
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (pingTimer) clearInterval(pingTimer);
        if (!cancelled) {
          scheduleReconnect();
        }
      };

      ws.onerror = () => {
        if (ws) ws.close();
      };
    };

    const scheduleReconnect = () => {
      if (cancelled) return;
      retryTimer = setTimeout(() => {
        retryMs = Math.min(retryMs * 1.5, 8000);
        connect();
      }, retryMs);
    };

    connect();

    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (pingTimer) clearInterval(pingTimer);
      if (ws) ws.close();
    };
  }, [enabled]);

  return { connected };
}
