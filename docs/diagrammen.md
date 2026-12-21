# Diagrams (plugin `diagrammen`)

As of 7-12-2026. Request from Jonas ("other things to move over"): a Visio alternative to draw
diagrams in the platform.

## What it does

Card **Diagrams** in **Studio** (group Documents), or right-click a `.diagram` or `.drawio` file
in Files → **Edit in Diagrams**.

- **Shapes** (drag or click on the left): rectangle, rounded, ellipse, diamond (decision),
  parallelogram (input/output), hexagon, triangle, cylinder (database), document, note, cloud,
  person, frame (group that takes its content along) and loose text.
- **Connect**: drag from one of the four points on the edge to another shape, or turn on
  **Connect**. Arrows follow the shapes when you move them. Lines straight, orthogonal (neatly
  around corners) or curved; arrow heads (none, arrow, open, diamond, circle) on each end; text on
  the line; colour, width, dashed line.
- **Edit**: double-click for text (double-click on an empty spot creates a text box), drag,
  resize with 8 handles (Shift keeps the ratio), select with a frame or Shift/Ctrl-click, align
  and distribute evenly, bring forward/send back, grid (10 px) on or off, zoom (Ctrl+mouse wheel)
  and pan (mouse wheel, space+drag or middle mouse button).
- **Style** on the right: fill, line and text colour (fixed colours or custom), font size, bold,
  text left/centre/right, line width, dashed line, position and size in numbers.
- **Pages** at the bottom: add, double-click = rename, right-click = delete.
- **Shortcuts**: Delete, Ctrl+Z/Y (undo/redo), Ctrl+C/V/D (copy, paste, duplicate), Ctrl+A,
  Ctrl+S (save), arrows (1 px, with Shift 10 px), Enter (text), Escape.
- **Save** as `.diagram` (JSON, `{"format":"platform-diagram","version":1,"pages":[...]}`) in
  Files; saving again overwrites with an etag check (someone else saved meanwhile = message,
  nothing lost). **Export** the current page as SVG or PNG (3× sharp), to the PC or to Files.
- **draw.io / diagrams.net** (`.drawio`, also compressed pages): shapes, text, colours,
  connections, arrow heads and groups are read; whatever has no counterpart becomes a rectangle.
  Saving always happens as `.diagram` (the original stays).
- **Draft**: the browser stores what you draw shortly after each change (localStorage), so a
  reload costs nothing; the page warns on close with unsaved changes.

## How

- Everything in the browser, nothing on the server: `web/src/diagram/model.ts` (the model, the
  geometry, the routes of orthogonal lines, SVG output, draw.io import, undo) and
  `web/src/diagram/DiagramEditor.tsx` (the canvas). Own chunk: only loads when you open the
  editor, the first load of the app does not grow.
- Text the user types always goes escaped into the SVG; colours pass a check (no `url(...)` or
  other injection in the exported SVG).
- Files up to 20 MB.

## Off

Plugin off (Admin → Plugins): the card in Studio and "Edit in Diagrams" disappear. The files
simply stay in Files.

## Deliberately not

- No reading of Visio files (`.vsdx`): that format is large and poorly documented. Whoever comes
  from Visio exports to draw.io first (diagrams.net reads `.vsdx`).
- No simultaneous co-editing (like Office): whoever saves last gets an etag message.
