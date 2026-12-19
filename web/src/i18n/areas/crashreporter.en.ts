import type { Translation } from "../types";
import type nl from "./crashreporter.nl";

// Crash reporter: Admin → Crash reporter (crashreporter/CrashreporterTab.tsx)
export default {
  title: "Crash reporter",
  intro:
    "Keeps errors from the server and the web app on this node, so you can view them, export them and report them as a bug on GitHub.",
  enabled: "Keep crashes",
  client: "Also keep errors from users' browsers",
  version: "Version",
  node: "Node",
  cluster: "cluster",
  standalone: "single server",
  systemLine: "{os} · Python {python}",
  system: "System",
  exportTxt: "Export (.txt)",
  exportJson: "Export (.json)",
  reportBug: "Report a bug on GitHub",
  reportThis: "Report this crash on GitHub",
  test: "Create test crash",
  testDone: "Test crash saved",
  clear: "Clear all",
  clearTitle: "Clear all crashes?",
  clearText: "The crashes of this node will be removed. Export them first if you still need them.",
  privacy:
    "Tokens and passwords are removed, but still check an export or report for names, addresses and IPs before you share it.",
  list: { one: "{n} crash", other: "{n} crashes" },
  filter: "Kind",
  all: "All",
  reload: "Refresh",
  none: "No crashes. Nice.",
  kinds: { server: "Server", web: "Web" },
  repeats: { one: "({n} more time)", other: "({n} more times)" },
  copy: "Copy",
  copied: "Copied",
  copyFailed: "Could not copy",
} satisfies Translation<typeof nl>;
