// Error codes of Disk usage (plugin schijfgebruik; api/app/routers/schijfgebruik.py and
// schijfscan.py). The Dutch text comes from the server, this is the English one.
export default {
  disk_scan_busy: { en: "A disk is already being read; try again in a moment" },
  disk_not_read: { en: "This folder has not been read yet" },
  disk_not_a_disk: {
    en: "This is not a disk but a view on the system itself (like /proc and /sys): there is nothing to read here",
  },
  disk_scan_file: { en: "This is not a scan file (made with the script or with QDirStat)" },
  disk_scan_files_full: { en: "There are already {max} scan files; remove one first" },
} satisfies Record<string, { en: string }>;
