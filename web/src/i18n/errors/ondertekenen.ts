// Foutcodes van Ondertekenen (plugin ondertekenen; app/routers/ondertekenen.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  sign_not_pdf: { en: "Only a PDF can be signed" },
  sign_pdf_encrypted: {
    en: "This PDF has a password; remove it first (Tools → PDF tools → Unlock)",
  },
  sign_pdf_locked: {
    en: "This PDF is locked: whoever certified it allows no more signatures",
  },
  sign_invalid_page: { en: "That page does not exist in this PDF" },
  sign_image_invalid: { en: "The signature must be a PNG image" },
  sign_image_small: { en: "Image too small: at least {min} pixels wide" },
  sign_timeout: { en: "This took too long" },
  sign_expired: { en: "You waited too long; start again" },
  sign_p12: {
    en: "The password is wrong, or this is not a certificate with a key (.p12, .pfx or .pem)",
  },
  sign_pem_cert: {
    en: "This key needs its certificate: also choose the certificate file (.crt, .cer or .pem) that belongs to it",
  },
  sign_no_tsa: { en: "No timestamp service has been set up (Admin → Plugins → Signing)" },
  sign_tsa: { en: "The timestamp service gave no timestamp; try again later" },
  sign_p12_expired: { en: "This certificate has expired (or is not valid yet)" },
  sign_p12_key: { en: "This kind of key cannot sign a PDF (RSA and ECC can)" },
  eid_certificate: { en: "The certificate on the card cannot be read" },
  eid_expired: { en: "The certificate on the card has expired (or is not valid yet)" },
  eid_unsupported: { en: "This card signs in a way we do not know (yet)" },
  eid_signature_invalid: {
    en: "The card's signature does not match its certificate; try again",
  },
} satisfies Record<string, { en: string }>;
