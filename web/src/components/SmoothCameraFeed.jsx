import React, { useEffect, useRef, useState } from 'react';
import { VideoOff } from 'lucide-react';

/**
 * Flicker-free camera preview component.
 * Preloads the next frame off-screen via `new Image()` and only swaps the visible image
 * once decoding succeeds, preventing blanking/blinking in Chromium/WebView2 & Chrome.
 */
export default function SmoothCameraFeed({
  src,
  alt = 'Camera view',
  live = false,
  intervalMs = 240,
  ecoIntervalMs = 2500,
  refreshTick = 0,
  className = 'w-full h-full object-contain',
  fallbackLabel = 'Camera stream waiting for frame...',
}) {
  const [visibleSrc, setVisibleSrc] = useState(null);
  const [hasError, setHasError] = useState(false);
  const inFlightRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!src) {
      setVisibleSrc(null);
      return undefined;
    }

    let timerId = null;
    const period = live ? Math.max(180, intervalMs) : Math.max(1200, ecoIntervalMs);

    const fetchNextFrame = () => {
      if (!mountedRef.current || inFlightRef.current) return;
      inFlightRef.current = true;
      const sep = src.includes('?') ? '&' : '?';
      const liveFlag = live || refreshTick > 0 ? '&live=1' : '';
      const urlWithBust = `${src}${sep}_t=${Date.now()}${liveFlag}`;

      const loader = new Image();
      loader.onload = () => {
        inFlightRef.current = false;
        if (!mountedRef.current) return;
        setVisibleSrc(urlWithBust);
        setHasError(false);
      };
      loader.onerror = () => {
        inFlightRef.current = false;
        if (!mountedRef.current) return;
        // Keep last good visible frame instead of flashing a broken icon
        setHasError((prev) => prev || visibleSrc === null);
      };
      loader.src = urlWithBust;
    };

    // Immediate grab when source or manual tick changes
    fetchNextFrame();
    timerId = setInterval(fetchNextFrame, period);

    return () => {
      clearInterval(timerId);
      inFlightRef.current = false;
    };
  }, [src, live, intervalMs, ecoIntervalMs, refreshTick]);

  if (!visibleSrc && hasError) {
    return (
      <div className="flex flex-col items-center justify-center gap-1.5 text-slate-400 text-xs p-4 text-center">
        <VideoOff className="h-6 w-6 text-slate-500" />
        <span>{fallbackLabel}</span>
      </div>
    );
  }

  if (!visibleSrc) {
    return (
      <div className="flex items-center justify-center text-slate-500 text-xs p-4">
        Loading preview...
      </div>
    );
  }

  return <img src={visibleSrc} alt={alt} className={className} />;
}
