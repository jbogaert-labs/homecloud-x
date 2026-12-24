// Error codes of Website changes (plugin websites; api/app/routers/websites.py). The Dutch text
// comes from the server, this is the English one.
export default {
  websites_too_many: { en: "You already follow the maximum number of websites" },
  websites_url: { en: "Give an address that starts with http or https" },
  websites_filter: { en: "We do not understand this filter (CSS selector or simple XPath)" },
  websites_headers: { en: "A header is not right: write name: value on every line" },
  websites_steps: { en: "A step is not right: pick an element for clicking and typing" },
  websites_import: { en: "We cannot find any websites in this file" },
  websites_import_size: { en: "This file is too large (at most 20 MB)" },
} satisfies Record<string, { en: string }>;
