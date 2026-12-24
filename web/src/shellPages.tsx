// De pagina's van de schil zelf: een adres dat niet bestaat, en een pagina waar je rol niet bij
// mag. Allebei met alleen het woordenboek "shell" (altijd geladen).

import type { JSX } from "react";
import { type MessageKey, t } from "./i18n";
import { Link } from "./links";
import type { RouteProps } from "./router";
import { EmptyState } from "./ui/EmptyState";
import { PageTitle } from "./ui/PageTitle";

/** Elk adres dat in de routetabel niet bestaat (*). */
export default function NotFound(_: RouteProps): JSX.Element {
  return (
    <main>
      <PageTitle>{t("shell.notFound.title")}</PageTitle>
      <EmptyState icon="warning" title={t("shell.notFound.text")} action={<Link to="/">{t("shell.notFound.home")}</Link>} />
    </main>
  );
}

/** Een route die bestaat, maar niet voor jouw rol (bijv. Beheer voor wie geen beheerder is). */
export function NoAccess(): JSX.Element {
  return (
    <main>
      <PageTitle>{t("shell.noAccess.title")}</PageTitle>
      <EmptyState
        icon="error"
        title={t("shell.noAccess.text")}
        action={<Link to="/">{t("shell.notFound.home")}</Link>}
      />
    </main>
  );
}

/** A page of a plugin that is off: say so, and where an administrator turns it on. */
export function PluginOff({ label, admin }: { label: MessageKey; admin: boolean }): JSX.Element {
  const name = t(label);
  return (
    <main>
      <PageTitle>{name}</PageTitle>
      <EmptyState
        icon="info"
        title={t("shell.pluginOff.title", { name })}
        action={
          admin ? (
            <Link to="/beheer/plugins" className="btn">
              {t("shell.pluginOff.open")}
            </Link>
          ) : (
            <Link to="/">{t("shell.notFound.home")}</Link>
          )
        }
      >
        <p>{admin ? t("shell.pluginOff.admin") : t("shell.pluginOff.user")}</p>
      </EmptyState>
    </main>
  );
}
