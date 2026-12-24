import { useEffect, useState } from "react";
import { isNativeApp } from "./platform";
import { appVersions, versionLine } from "./version";

/**
 * Mobile B1 (plan §3.2 "About"): inside the app, Settings › Help shows which app build is on this phone (the web build
 * id plus the app's version and build number) - what support asks first. Nothing on the web.
 */
export function AppVersionRow({ native = isNativeApp() }: { native?: boolean }) {
  const [line, setLine] = useState("");
  useEffect(() => {
    if (!native) return;
    let live = true;
    void appVersions().then((v) => { if (live) setLine(versionLine(v)); });
    return () => { live = false; };
  }, [native]);
  if (!native) return null;
  return (
    <div id="app-version" data-app-version className="flex scroll-mt-20 items-center justify-between gap-3 text-t13">
      <span className="text-fg-muted">App version</span>
      <span className="tabular-nums text-fg">{line || "…"}</span>
    </div>
  );
}
