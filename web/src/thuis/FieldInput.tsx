// Het invoerveld van één veld van Thuis (api.ts, FieldDef), voor de formulieren van alle onderdelen.

import type { JSX } from "react";
import { CHOICES, choiceLabel, type FieldDef } from "./api";

export function FieldInput({ def, value, onChange, id, ...aria }: { def: FieldDef; value: string | boolean; onChange: (v: string | boolean) => void; id: string }): JSX.Element {
  if (def.type === "bool") return <input id={id} {...aria} type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />;
  if (def.type === "long" || def.type === "list") return <textarea id={id} {...aria} rows={def.type === "list" ? 5 : 4} value={String(value)} onChange={(e) => onChange(e.target.value)} />;
  if (def.type === "choice" && def.choices) {
    return (
      <select id={id} {...aria} value={String(value)} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {(CHOICES[def.choices] ?? []).map((c) => (
          <option key={c} value={c}>
            {choiceLabel(def.choices!, c)}
          </option>
        ))}
        {value !== "" && !(CHOICES[def.choices] ?? []).includes(String(value)) && <option value={String(value)}>{String(value)}</option>}
      </select>
    );
  }
  const type = def.type === "number" ? "number" : def.type === "date" ? "date" : def.type === "url" ? "url" : "text";
  return <input id={id} {...aria} type={type} step={def.type === "number" ? "any" : undefined} value={String(value)} onChange={(e) => onChange(e.target.value)} />;
}
