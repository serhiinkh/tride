import { type ComponentProps, createContext, type ReactNode, useContext, useMemo } from "react";
import { Link } from "react-router-dom";

import { useTicketsByKey } from "@/hooks/useJira";
import { linkTickets, ticketKeys } from "@/lib/ticketKeys";

const NONE: ReadonlyMap<string, string> = new Map();
const TicketLinksContext = createContext(NONE);

/** Inside it, `AssistantMarkdown` and `DocumentText` show the keys of tickets as links. Only
 *  tickets that this person can open, so the server is asked which of the keys in `texts` those are. */
export function TicketLinks({
  projectId,
  texts,
  exceptId,
  children,
}: {
  projectId: string;
  texts: readonly string[];
  /** The ticket of this page, which needs no link to itself. */
  exceptId?: string;
  children: ReactNode;
}) {
  const keys = useMemo(() => ticketKeys(texts), [texts]);
  const found = useTicketsByKey(projectId, keys).data;
  const links = useMemo(
    () =>
      new Map(
        Object.entries(found ?? {})
          .filter(([, id]) => id !== exceptId)
          .map(([key, id]) => [key, `/projects/${projectId}/files/t/${id}`]),
      ),
    [found, exceptId, projectId],
  );
  return <TicketLinksContext.Provider value={links}>{children}</TicketLinksContext.Provider>;
}

/** For `rehypePlugins`. */
export function useTicketLinks() {
  const links = useContext(TicketLinksContext);
  return useMemo<[typeof linkTickets, ReadonlyMap<string, string>]>(() => [linkTickets, links], [links]);
}

/** A link in a text. One to a ticket stays in the app. Another opens only on a click, in a new tab
 *  that never learns the address of this one. */
export function TextLink({ children, href, ...props }: ComponentProps<"a"> & { "data-ticket"?: string }) {
  if (props["data-ticket"] && href) {
    return <Link to={href} title="Open ticket">{children}</Link>;
  }
  return (
    <a {...props} href={href} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
      {children}
    </a>
  );
}
