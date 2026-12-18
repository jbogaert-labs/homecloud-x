"""DLNA/UPnP-mediaserver (plugin dlna): films, series, video's en muziek afspelen op tv's,
receivers en apps die DLNA kennen, zonder eigen app van het platform.

Een eigen asyncio-server in het API-proces, zoals de NAS-protocollen (app/nas/ftp.py):

- ssdp: gevonden worden. Luistert op UDP 1900 (multicast 239.255.255.250), antwoordt op
  M-SEARCH en meldt zich elke 15 minuten aan (NOTIFY ssdp:alive; ssdp:byebye bij het stoppen).
- server: een kleine HTTP/1.1-server op de poort van de plugin (standaard 8200): de
  beschrijving van het toestel, de SOAP-acties van ContentDirectory en ConnectionManager (plus
  X_MS_MediaReceiverRegistrar voor Xbox en Samsung), en de bestanden zelf met Range (spoelen).
- content: de boom die een tv ziet (bibliotheken → films / series → seizoenen → afleveringen /
  albums, artiesten en nummers) uit de rijen van media, als DIDL-Lite (didl).

Geen inloggen: DLNA kent dat niet. Daarom:
- de server toont de bibliotheken van één account (de instelling Account; leeg = de oudste
  beheerder), precies wat die persoon in Media ziet, zonder het kinderslot;
- alleen toestellen uit een privé-netwerk (10/8, 172.16/12, 192.168/16, fc00::/7, loopback) of
  uit de netwerken van de instelling Extra netwerken krijgen antwoord.

Alleen direct afspelen: het bestand gaat zoals het is naar de tv (geen transcoderen). Wat de tv
niet kan afspelen, speelt hij niet af. Ondertitels: een externe .srt gaat mee (CaptionInfo.sec
voor Samsung en LG, en een eigen res voor de rest).

Multicast komt niet door het bridge-netwerk van Docker: de container heeft `network_mode: host`
nodig (of macvlan), anders vinden tv's de server niet. Het adres dat de server aankondigt is de
instelling Adres, anders PLATFORM_LAN_ADDRESS, anders het IP van de uitgaande route.
"""
