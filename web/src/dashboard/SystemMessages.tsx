// The notices of the server on the dashboard, in the language of the app. A chunk of its own: the
// texts are those of Admin, which most visitors of the dashboard never need.

import type { JSX } from "react";
import type { Notice } from "../admin/api";
import { noticeText } from "../admin/format";

export default function SystemMessages({ notices }: { notices: readonly Notice[] }): JSX.Element {
  return (
    <>
      {notices.slice(0, 4).map((n) => (
        <p key={n.code || n.text} className="muted">
          {noticeText(n)}
        </p>
      ))}
    </>
  );
}
