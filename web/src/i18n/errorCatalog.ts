// All error catalogs (errors/*.ts) merged into one module. index.ts imports this file
// dynamically, so the English app fetches one chunk instead of one request per catalog.
import type { ErrorCatalog } from "./types";

const catalogs = import.meta.glob("./errors/*.ts", { eager: true, import: "default" }) as Record<
  string,
  ErrorCatalog
>;

const merged: ErrorCatalog = Object.assign({}, ...Object.values(catalogs)) as ErrorCatalog;
export default merged;
