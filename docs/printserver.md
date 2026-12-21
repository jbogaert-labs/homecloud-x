# Print server (plugin `printserver`)

As of 13-12-2026, thread "Build the print server plugin". Request from Jonas: a print server as a
plugin, with all well-known, commonly used protocols, a choice of drivers and sharing options per
printer.

## The choice: CUPS for the drivers, the rest own code

A printer driver is decades of work: converting PDF to PostScript, PCL or the raster format of one
particular model, with the right paper trays, colour profiles and duplex. Building that ourselves
takes months and would work worse than what already exists. Therefore **CUPS 2.4 with
cups-filters** runs as the backbone for the drivers, in an **own container**
(`infra/printserver`). The container brings over 18,000 PPDs (Gutenprint, HPLIP,
Foomatic/OpenPrinting, brlaser, splix, foo2zjs, Epson ESC/P-R, Brother P-touch, Ricoh, Kyocera,
Samsung, Canon...) and creates a driver itself for printers that speak IPP Everywhere or AirPrint.

CUPS listens **only on a Unix socket** in a shared folder; no network port, no web interface, no
own announcement, no own users. Everything devices see is own code in the platform's API process:

| Part | Where | What |
|---|---|---|
| IPP and IPPS | `app/printserver/front.py` | the front door on port 631 (http and TLS on the same port), login, permissions, the job owner, only the operations a device needs |
| IPP encoding | `app/printserver/ipp.py` | lossless reading and writing (RFC 8010) |
| LPD and raw | `app/printserver/lpd.py` | LPD/LPR (RFC 1179) on 515, raw ("JetDirect") on 9100-9109, one port per printer |
| SMB | `app/printserver/smbprint.py` + `app/nas/smb.py` | print shares in the own SMB2 server of `nas-smb` (hook `smb_printer`) |
| Announcing | `infra/printserver/mdns.py` | own mDNS/DNS-SD (standard library only, no avahi): AirPrint, Mopria, IPP Everywhere; also finds printers in the network |
| Admin | `app/routers/printserver.py`, `app/printserver/config.py` | printers, drivers, permissions (setting `printserver`, no migration) |
| Steering CUPS | `app/printserver/serve.py`, `app/printserver/cups.py` | keeping the queues in CUPS in line with Admin |
| Web | `web/src/printers/` | page **Printers** (Tools → Network & systems), right-click **Print…** in Files |

The platform is the source: CUPS gets its queues from the setting. After a failover to a node
where CUPS knows nothing yet, the task puts them back within seconds.

## Protocols and ports

| Protocol | Port | For | Login |
|---|---|---|---|
| IPP (http) and IPPS (TLS) | 631/tcp (option `ipp_port`) | Windows, macOS, iPhone/iPad, Android, Linux, ChromeOS | Basic auth: e-mail address or name, password or app password |
| AirPrint, Mopria, IPP Everywhere | 5353/udp (mDNS, the container) | seeing printers automatically on phones and Macs | like IPP |
| LPD/LPR | 515/tcp (option `lpd_port`) | older devices, Windows "LPR port", scanners | none: per IP |
| raw (JetDirect) | 9100-9109/tcp, per printer | Windows "Standard TCP/IP port", devices that only send to 9100 | none: per IP |
| SMB | 445/tcp (plugin `nas-smb`) | `smb://server/<printer>` (macOS, Linux), Windows with a local port `\\server\<printer>` | NTLM like the NAS |

IPPS uses the platform's certificate (`tls_dir`), otherwise an own certificate in the plugin's
folder (DATA_ROOT/printserver). A printer's address is `ipp://<server>:631/printers/<name>` (also
`/ipp/print/<name>`).

## Drivers

Per printer, in the Admin form:

- **Driverless (IPP Everywhere/AirPrint)**: the default for printers from after ±2015. CUPS asks
  the printer its attributes and creates the driver itself with them. Only with an `ipp://` or
  `ipps://` address. If the printer does not answer (off, no IPP), Admin says so and the task
  retries every minute.
- **From the list**: search by make or model in the container's PPDs.
- **Own PPD**: upload a .ppd (or .ppd.gz) from the manufacturer, at most 4 MB; stored in the
  plugin's folder (`plugins.state_dir`: DATA_ROOT/printserver/ppd) by its sha256.
- **Generic PostScript** and **generic PCL**: for older laser printers.
- **Raw**: convert nothing; the device already sends the right format (e.g. a Windows PC with the
  manufacturer's driver).

## The printer's address

`ipp://` and `ipps://` (recommended), `http(s)://`, `socket://IP:9100`, `lpd://IP/queue` and
`smb://` (a printer shared by a Windows PC). **Search the network** finds IPP printers via mDNS
and fills in the address and "driverless"; **Check** asks an address its make, model and
capabilities. Give printers a fixed IP in the DHCP server.

Not: USB printers (the container runs in an LXC without USB) and `dnssd://` addresses (that needs
avahi in the container; use the IP).

## Sharing per printer

- **Protocols**: IPP/AirPrint (on by default), **Announce in the network** (Bonjour/mDNS), LPD, a
  raw port (9100-9109) and SMB. Every printer is also the name of its LPD queue and SMB share.
- **Who may print**: *everyone in the LAN* (without login), *everyone with an account* (no guests)
  or *chosen users and groups*. Admins always may. Reading (state, paper, ink) is allowed for
  everyone who reaches the port.
- **Default settings**: paper (A4, Letter, A5, A3, Legal), simplex or duplex, colour.
- **Default printer**: what devices suggest and what Print in Files chooses first.

### Devices without login

LPD and raw know no login, and Windows' IPP driver asks for no password (it gives up after a 401).
The plugin option **Devices without login** links an IP or subnet to a user:
`192.168.1.20 jo@example.com; 192.168.1.0/24 an@example.com` (the narrowest rule wins). That device
then prints as that user, with their permissions. For a printer with access *everyone in the LAN*
it is not needed; such jobs are in the name of `anoniem@<IP>`.

Failed logins count per IP towards the WebDAV and NAS counter (the same blocking).

## Connecting

The **Printers** page shows the addresses and the steps per printer; in short:

- **iPhone, iPad, Mac**: the printer is there by itself (AirPrint). Mac without Bonjour: System
  Settings → Printers → + → IP, protocol IPP, queue `printers/<name>`.
- **Android**: Settings → Connected devices → Printing → Default print service (or the app
  Mopria): the printer appears by itself.
- **Windows 10/11**: Add printer → "The printer that I want isn't listed" → "Select a shared
  printer by name" → `http://<server>:631/printers/<name>`. No password prompt: put the PC's IP in
  *Devices without login*, or give the printer access *everyone in the LAN*. Via SMB: local printer
  → new port *Local Port* `\\<server>\<name>` → the manufacturer's driver on the PC (the server then
  passes it on without converting; choose driver *raw* or let CUPS recognise the format). Opening
  `\\<server>\<name>` directly (Point-and-Print) does not work: that needs Windows' spoolss RPC,
  which the own SMB server does not have.
- **Linux**: the printer is there by itself (cups-browsed), or
  `lpadmin -p <name> -E -v ipp://<server>:631/printers/<name> -m everywhere`.
- **From the platform**: Files → right-click a PDF, image or text file → **Print…** (printer,
  copies, pages, paper, duplex, colour).

## Jobs

Everyone sees their own jobs (running and finished) on the Printers page and can cancel them; an
admin sees and cancels everyone's. CUPS keeps finished jobs for a day (`PreserveJobHistory 1d`),
not the documents themselves (`PreserveJobFiles No`). A test page per printer is in Admin.

## Installing

### Single

In `/opt/platform/.env`: `PRINTSERVER=aan`, then `install.sh` again (or `docker compose ... up -d`
with `compose.printserver.yaml`). Then turn on Admin → Plugins → **Print server**.
`compose.printserver.yaml` publishes 631 (`IPP_PORT`), 515 (`LPD_PORT`) and 9100-9109, and shares
the volume `printserver-run` (CUPS' socket) with the app. The container runs with
`network_mode: host` for mDNS (multicast); CUPS itself only listens on the socket.

### Cluster (ClusterForge)

The `media-platform` template builds the container along when the parameter **Print server** is
on, starts it only on the node with the VIP (like the app) and opens ports 631, 515 and 9100-9109
only from the LAN, with the parameter **Printer ports only from** (like *NAS ports only from*). Fill
in the **External address** (the VIP) at the plugin: that address goes into AirPrint and the
printer URIs. Jobs still in the queue at a failover are lost (the spool is per node); the printers
themselves come back by themselves.

## Deliberately not

- No Point-and-Print for Windows (spoolss RPC, handing out drivers): IPP or a local port works
  without it.
- No USB, no fax, no CUPS web interface, no printer management over IPP (the front door refuses
  CUPS-Add-Modify-Printer and the like: you manage printers in the web app).
- No quotas or cost centres per user (possible later from the job history).
- Not to the internet: the ports only in the LAN; Nginx Proxy Manager does not forward them.

## Testing

`api/tests/test_printserver.py` (a fake CUPS on a Unix socket): IPP round trip without loss,
permissions and devices without login, queues to CUPS, driverless, the front door (IPP, IPPS,
icons), LPD and raw, printing from Files and jobs, SMB. The container itself was tested by hand
(PDF to PostScript, raw unchanged, 18,084 PPDs in 1.9 s, mDNS answers and searching).
