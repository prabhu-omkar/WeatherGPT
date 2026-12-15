"use client";

import { Component, type ReactNode } from "react";

/** If the globe fails (no WebGL, or its code did not download), the forecast panel must keep working. */
export class MapBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? <MapUnavailable /> : this.props.children;
  }
}

export function MapUnavailable() {
  return (
    <div className="flex h-full items-center justify-center pl-[452px] pr-8 text-center">
      <p className="max-w-[34ch] text-[14px] leading-relaxed text-muted">The 3D globe couldn&apos;t start on this device. Search still works, and the forecast appears on the left.</p>
    </div>
  );
}
