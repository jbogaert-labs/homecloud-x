// Mail (plugin mail): the errors of /api/v1/mail that the server checks before connecting
export default {
  mail_private: { en: "Only an admin can set up a mail server in the own network" },
  mail_relay_sender: { en: "Through the admin's relay you can only send with your own address" },
} satisfies Record<string, { en: string }>;
