// The notices of /admin/status as plain lines, in the language of the user (the server sends a code
// with a Dutch text). For the dashboard tile; a chunk of its own, with the area admin.
import type { JSX } from "react";
import type { SystemStatus } from "../api";
import type { AdminStatus } from "./api";
import { noticeText } from "./format";

export default function SystemNotices({ status }: { status: SystemStatus }): JSX.Element {
  // An older server only sends messages
  const found =
    (status as Partial<AdminStatus>).notices ?? status.messages.map((text) => ({ code: "", params: {}, text }));
  return (
    <>
      {found.slice(0, 4).map((n) => (
        <p key={`${n.code}:${n.text}`} className="muted">
          {noticeText(n)}
        </p>
      ))}
    </>
  );
}
