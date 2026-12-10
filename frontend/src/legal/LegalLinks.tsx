import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { LEGAL_SLUGS, LEGAL_TITLES, legalPath } from "./legal";

/** Owner order 10 Dec (company launch, Google sign-in): the home page links the Privacy notice and the Terms of use (Google's
 * consent-screen check asks for it). Nothing while the operator has the legal pages off (the list answers 404). */
export default function LegalLinks() {
  const [on, setOn] = useState(false);
  useEffect(() => {
    let live = true;
    api.legalDocuments().then((d) => { if (live) setOn(d.documents.length > 0); }).catch(() => { if (live) setOn(false); });
    return () => { live = false; };
  }, []);
  if (!on) return null;
  return (
    <nav aria-label="Legal pages" className="flex flex-wrap justify-center gap-x-space-4 gap-y-space-1 text-t12" data-legal-links>
      {LEGAL_SLUGS.map((s) => (
        <Link key={s} to={legalPath(s)}
          className="inline-flex min-h-11 items-center rounded-control text-fg-muted hover:text-fg md:min-h-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand">
          {LEGAL_TITLES[s]}
        </Link>
      ))}
    </nav>
  );
}
