// PDF's vergelijken (zoals "Compare" van Stirling PDF): de tekst van twee PDF's naast elkaar
// gelegd, per pagina, met alleen de stukken die verschillen. De tekst haalt de server
// (/api/v1/tools/pdf/text); vergelijken gebeurt in de browser (lib/pdfdiff.ts). Or as you see
// them: the server lays the pages over each other and gives a PDF with what went in red and
// what is new in green (/api/v1/tools/pdf/diff).
import { type JSX, useEffect, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { type Hunk, hunks, withPages } from "../lib/pdfdiff";
import { downloadBlob, FileButton, Pick, Row } from "../parts";
import { whenFree } from "../busy";
import { fileName } from "./PdfTool";

interface Side {
  name: string;
  file?: File;
  id?: string;
}

const MARKER = "§§";

async function textOf(side: Side): Promise<string> {
  const form = new FormData();
  if (side.file) form.append("files", side.file);
  if (side.id) form.append("ids", side.id);
  const res = await api.rawRequest("/api/v1/tools/pdf/text", { method: "POST", body: form });
  if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
  return res.text();
}

export function PdfCompare(): JSX.Element {
  const { query } = useLocation();
  const ids = (query.get("ids") ?? "").split(",").filter(Boolean).slice(0, 2);
  const [sides, setSides] = useState<(Side | null)[]>([null, null]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Hunk[] | null | "big">(null);
  const [mode, setMode] = useState<"text" | "visual">("text");
  const [dpi, setDpi] = useState(72);
  const [made, setMade] = useState<string | null>(null);

  // Twee PDF's uit Bestanden (?ids=a,b): hun namen ophalen
  useEffect(() => {
    if (!ids.length) return;
    let live = true;
    Promise.all(ids.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((nodes) => {
      if (live) setSides(nodes.map((n) => (n && n.kind === "file" ? { name: n.name, id: n.id } : null)).concat([null, null]).slice(0, 2));
    });
    return () => {
      live = false;
    };
  }, [ids.join(",")]);

  function pick(i: number, file: File) {
    const next = [...sides];
    next[i] = { name: file.name, file };
    setSides(next);
    setResult(null);
    setMade(null);
  }

  /** As you see them: one PDF back, with the differences marked on every page. */
  async function visual() {
    const [a, b] = sides;
    if (!a || !b) return;
    setError(null);
    setMade(null);
    // The server puts uploads before files from Files: mixed, the two would change places
    if (!!a.file !== !!b.file) return setError(t("tools.pdfCompare.mixed"));
    setBusy(true);
    const form = new FormData();
    for (const side of [a, b]) if (side.file) form.append("files", side.file);
    form.append("ids", [a, b].flatMap((side) => (side.id ? [side.id] : [])).join(","));
    form.append("opts", JSON.stringify({ dpi }));
    try {
      const res = await whenFree(() => api.rawRequest("/api/v1/tools/pdf/diff", { method: "POST", body: form }));
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => ({})));
      const name = fileName(res, "vergelijking.pdf");
      downloadBlob(await res.blob(), name);
      setMade(name);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function compare() {
    const [a, b] = sides;
    if (!a || !b) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const [ta, tb] = await Promise.all([textOf(a), textOf(b)]);
      const found = hunks(withPages(ta, MARKER), withPages(tb, MARKER), MARKER);
      setResult(found === null ? "big" : found);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const label = (h: Hunk) => (h.page ? t("tools.pdfCompare.page", { n: h.page.slice(MARKER.length + 1) }) : t("tools.pdfCompare.start"));
  return (
    <>
      <p className="muted">{t("tools.pdfCompare.intro")}</p>
      <div className="tools-two">
        {[0, 1].map((i) => (
          <section key={i} aria-label={i === 0 ? t("tools.pdfCompare.first") : t("tools.pdfCompare.second")}>
            <h3>{i === 0 ? t("tools.pdfCompare.first") : t("tools.pdfCompare.second")}</h3>
            <p>{sides[i]?.name ?? <span className="muted">{t("tools.pdfCompare.none")}</span>}</p>
            <FileButton label={t("tools.pdf.chooseFile")} accept=".pdf,application/pdf" onFile={(f) => pick(i, f)} />
          </section>
        ))}
      </div>
      <Row>
        <Pick
          label={t("tools.pdfCompare.mode")}
          value={mode}
          options={[
            ["text", t("tools.pdfCompare.modeText")],
            ["visual", t("tools.pdfCompare.modeVisual")],
          ]}
          onChange={setMode}
        />
        {mode === "visual" && (
          <Pick
            label={t("tools.pdfCompare.detail")}
            value={dpi}
            options={[
              [50, t("tools.pdfCompare.detailLow")],
              [72, t("tools.pdfCompare.detailNormal")],
              [150, t("tools.pdfCompare.detailHigh")],
            ]}
            onChange={setDpi}
          />
        )}
        <Button variant="primary" icon={mode === "visual" ? "download" : "search"} busy={busy} disabled={!sides[0] || !sides[1] || busy} onClick={() => void (mode === "visual" ? visual() : compare())}>
          {mode === "visual" ? t("tools.pdfCompare.runVisual") : t("tools.pdfCompare.run")}
        </Button>
      </Row>
      {mode === "visual" && <p className="muted">{t("tools.pdfCompare.visualHint")}</p>}
      {made && <p role="status">{t("tools.pdfCompare.made", { name: made })}</p>}
      {error && <p role="alert">{error}</p>}
      {result === "big" && <p role="alert">{t("tools.diff.tooBig")}</p>}
      {Array.isArray(result) &&
        (result.length === 0 ? (
          <p>{t("tools.pdfCompare.same")}</p>
        ) : (
          <>
            <p className="muted">{t("tools.pdfCompare.summary", { n: result.length })}</p>
            {result.map((h, i) => (
              <section key={i} className="tools-pdf-hunk">
                <h4>{label(h)}</h4>
                <pre className="tools-diff">
                  {h.lines
                    .filter((l) => !l.text.startsWith(`${MARKER} `))
                    .map((l, k) => (
                      <div key={k} className={`tools-diff-${l.kind}`}>
                        {l.kind === "add" ? "+ " : l.kind === "del" ? "- " : "  "}
                        {l.text}
                      </div>
                    ))}
                </pre>
              </section>
            ))}
          </>
        ))}
    </>
  );
}
