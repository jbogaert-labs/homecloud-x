// Rechtsklik → Naar je telefoon (plugin telefoon): het bestand gaat naar een gekoppelde telefoon,
// die het downloadt naar Downloads. Eén telefoon die verbonden is: meteen; meer: kies er een.
import { type JSX, useState } from "react";
import { createRoot } from "react-dom/client";
import { errorText, loadAreas, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { toast } from "../ui/toast";
import { getOverview, type Phone, sendFile } from "./api";

async function send(phone: Phone, node: { id: string; name: string }): Promise<boolean> {
  try {
    await sendFile(phone.id, node.id);
    toast(t("telefoon.files.sent", { name: node.name, phone: phone.name }), { kind: "ok" });
    return true;
  } catch (e) {
    toast(errorText(e), { kind: "error" });
    return false;
  }
}

function Choose({ phones, node, onClose }: { phones: Phone[]; node: { id: string; name: string }; onClose(): void }): JSX.Element {
  const [busy, setBusy] = useState<string | null>(null);
  return (
    <Dialog title={t("telefoon.files.chooseTitle", { name: node.name })} onClose={onClose} size="s">
      <ul className="tf-choose">
        {phones.map((p) => (
          <li key={p.id}>
            <Button
              icon="phone"
              busy={busy === p.id}
              onClick={async () => {
                setBusy(p.id);
                if (await send(p, node)) onClose();
                setBusy(null);
              }}
            >
              {p.name}
            </Button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

export async function sendToPhone(node: { id: string; name: string }): Promise<void> {
  await loadAreas(["telefoon"]);
  const { devices } = await getOverview();
  const online = devices.filter((d) => d.enabled && d.online);
  if (!online.length) {
    toast(t(devices.length ? "telefoon.files.noneOnline" : "telefoon.files.noPhone"), { kind: "error" });
    return;
  }
  if (online.length === 1) {
    await send(online[0], node);
    return;
  }
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<Choose phones={online} node={node} onClose={close} />);
}
