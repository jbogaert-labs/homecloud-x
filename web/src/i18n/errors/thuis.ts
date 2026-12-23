// Foutcodes van Thuis (plugins thuis-*; app/routers/thuis*.py) en Netwerk testen (netwerk-*). De
// Nederlandse tekst komt van de server, dit is de Engelse.
export default {
  thuis_invalid: { en: "This value is not valid" },
  thuis_read_only: { en: "This was shared with you to look at" },
  thuis_pick_vehicle: { en: "Choose a vehicle" },
  thuis_other_owner: { en: "That vehicle belongs to someone else" },
  thuis_other_vehicle: { en: "That part belongs to another vehicle" },
  thuis_no_stock: { en: "You do not have that many left" },
  thuis_share_person: { en: "You cannot share with this person" },
  thuis_file: { en: "That file is not in the folder of this item" },
  thuis_import: { en: "Importing failed" },
  thuis_ha: { en: "Home Assistant could not be reached" },
  no_root: { en: "You have no files of your own" },
  sitecheck_invalid: { en: "This address cannot be checked" },
} satisfies Record<string, { en: string }>;
