// Error codes of Bookmarks (plugin bladwijzers; api/app/routers/bladwijzers.py). The Dutch text
// comes from the server, this is the English one.
export default {
  bookmark_read_only: { en: "You can only view this folder" },
  bookmark_url: { en: "Give an address that starts with http or https" },
  bookmark_color: { en: "The colour must be empty or like #1d5fd1" },
  bookmark_exists: { en: "You already have this link: {title}" },
  bookmark_too_many: { en: "You have reached the maximum number of bookmarks" },
  bookmark_name: { en: "Give the folder a name" },
  bookmark_loop: { en: "A folder cannot be inside itself" },
  bookmark_import: { en: "This is not a bookmarks file of a browser and not a Linkwarden export" },
} satisfies Record<string, { en: string }>;
