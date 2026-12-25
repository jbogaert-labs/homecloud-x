"""De XML van de DLNA-server: de beschrijving van het toestel en de diensten (SCPD), SOAP in en
uit, en DIDL-Lite voor wat Browse teruggeeft. Alleen tekst; geen database, geen netwerk."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

DEVICE_TYPE = "urn:schemas-upnp-org:device:MediaServer:1"
CDS = "urn:schemas-upnp-org:service:ContentDirectory:1"
CMS = "urn:schemas-upnp-org:service:ConnectionManager:1"
MRR = "urn:microsoft.com:service:X_MS_MediaReceiverRegistrar:1"
SERVICES = {
    "cds": (CDS, "urn:upnp-org:serviceId:ContentDirectory"),
    "cms": (CMS, "urn:upnp-org:serviceId:ConnectionManager"),
    "mrr": (MRR, "urn:microsoft.com:serviceId:X_MS_MediaReceiverRegistrar"),
}
MAX_SOAP = 64 * 1024
# Afspelen van het begin en spoelen op bytes (OP=01); streaming, achtergrond, DLNA 1.5
FLAGS = "01700000000000000000000000000000"
FEATURES = f"DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS={FLAGS}"
SERVER = "Linux/1.0 UPnP/1.0 platform-dlna/1.0"


def device_xml(*, udn: str, name: str, base: str, version: str) -> str:
    services = "".join(
        f"<service><serviceType>{st}</serviceType><serviceId>{sid}</serviceId>"
        f"<SCPDURL>/{key}.xml</SCPDURL><controlURL>/ctl/{key}</controlURL>"
        f"<eventSubURL>/evt/{key}</eventSubURL></service>"
        for key, (st, sid) in SERVICES.items()
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<root xmlns="urn:schemas-upnp-org:device-1-0" '
        'xmlns:dlna="urn:schemas-dlna-org:device-1-0" '
        'xmlns:sec="http://www.sec.co.kr/dlna">'
        "<specVersion><major>1</major><minor>0</minor></specVersion>"
        f"<URLBase>{escape(base)}</URLBase>"
        "<device>"
        f"<deviceType>{DEVICE_TYPE}</deviceType>"
        f"<friendlyName>{escape(name)}</friendlyName>"
        "<manufacturer>platform</manufacturer>"
        "<manufacturerURL>https://github.com/jbogaert-labs/homecloud-x</manufacturerURL>"
        "<modelDescription>Media van het platform via DLNA</modelDescription>"
        "<modelName>Windows Media Connect compatible (platform)</modelName>"
        f"<modelNumber>{escape(version or '1')}</modelNumber>"
        f"<serialNumber>{escape(udn[5:13])}</serialNumber>"
        f"<UDN>{escape(udn)}</UDN>"
        "<dlna:X_DLNADOC>DMS-1.50</dlna:X_DLNADOC>"
        "<sec:ProductCap>smi,DCM10,getMediaInfo.sec,getCaptionInfo.sec</sec:ProductCap>"
        f"<serviceList>{services}</serviceList>"
        f"<presentationURL>{escape(base)}/</presentationURL>"
        "</device></root>"
    )


def _arg(name: str, direction: str, var: str) -> str:
    return (
        f"<argument><name>{name}</name><direction>{direction}</direction>"
        f"<relatedStateVariable>{var}</relatedStateVariable></argument>"
    )


def _action(name: str, *args: tuple[str, str, str]) -> str:
    inner = "".join(_arg(*a) for a in args)
    return f"<action><name>{name}</name><argumentList>{inner}</argumentList></action>"


def _var(name: str, kind: str, events: bool = False, allowed: tuple[str, ...] = ()) -> str:
    values = "".join(f"<allowedValue>{v}</allowedValue>" for v in allowed)
    allowed_xml = f"<allowedValueList>{values}</allowedValueList>" if values else ""
    return (
        f'<stateVariable sendEvents="{"yes" if events else "no"}">'
        f"<name>{name}</name><dataType>{kind}</dataType>{allowed_xml}</stateVariable>"
    )


def _scpd(actions: list[str], variables: list[str]) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<scpd xmlns="urn:schemas-upnp-org:service-1-0">'
        "<specVersion><major>1</major><minor>0</minor></specVersion>"
        f"<actionList>{''.join(actions)}</actionList>"
        f"<serviceStateTable>{''.join(variables)}</serviceStateTable></scpd>"
    )


def scpd(key: str) -> str | None:
    if key == "cds":
        return _scpd(
            [
                _action("GetSearchCapabilities", ("SearchCaps", "out", "SearchCapabilities")),
                _action("GetSortCapabilities", ("SortCaps", "out", "SortCapabilities")),
                _action("GetSystemUpdateID", ("Id", "out", "SystemUpdateID")),
                _action(
                    "Browse",
                    ("ObjectID", "in", "A_ARG_TYPE_ObjectID"),
                    ("BrowseFlag", "in", "A_ARG_TYPE_BrowseFlag"),
                    ("Filter", "in", "A_ARG_TYPE_Filter"),
                    ("StartingIndex", "in", "A_ARG_TYPE_Index"),
                    ("RequestedCount", "in", "A_ARG_TYPE_Count"),
                    ("SortCriteria", "in", "A_ARG_TYPE_SortCriteria"),
                    ("Result", "out", "A_ARG_TYPE_Result"),
                    ("NumberReturned", "out", "A_ARG_TYPE_Count"),
                    ("TotalMatches", "out", "A_ARG_TYPE_Count"),
                    ("UpdateID", "out", "A_ARG_TYPE_UpdateID"),
                ),
            ],
            [
                _var("SearchCapabilities", "string"),
                _var("SortCapabilities", "string"),
                _var("SystemUpdateID", "ui4", events=True),
                _var("A_ARG_TYPE_ObjectID", "string"),
                _var("A_ARG_TYPE_Result", "string"),
                _var(
                    "A_ARG_TYPE_BrowseFlag",
                    "string",
                    allowed=("BrowseMetadata", "BrowseDirectChildren"),
                ),
                _var("A_ARG_TYPE_Filter", "string"),
                _var("A_ARG_TYPE_SortCriteria", "string"),
                _var("A_ARG_TYPE_Index", "ui4"),
                _var("A_ARG_TYPE_Count", "ui4"),
                _var("A_ARG_TYPE_UpdateID", "ui4"),
            ],
        )
    if key == "cms":
        return _scpd(
            [
                _action(
                    "GetProtocolInfo",
                    ("Source", "out", "SourceProtocolInfo"),
                    ("Sink", "out", "SinkProtocolInfo"),
                ),
                _action(
                    "GetCurrentConnectionIDs", ("ConnectionIDs", "out", "CurrentConnectionIDs")
                ),
            ],
            [
                _var("SourceProtocolInfo", "string", events=True),
                _var("SinkProtocolInfo", "string", events=True),
                _var("CurrentConnectionIDs", "string", events=True),
            ],
        )
    if key == "mrr":
        return _scpd(
            [
                _action(
                    "IsAuthorized",
                    ("DeviceID", "in", "A_ARG_TYPE_DeviceID"),
                    ("Result", "out", "A_ARG_TYPE_Result"),
                ),
                _action(
                    "IsValidated",
                    ("DeviceID", "in", "A_ARG_TYPE_DeviceID"),
                    ("Result", "out", "A_ARG_TYPE_Result"),
                ),
            ],
            [_var("A_ARG_TYPE_DeviceID", "string"), _var("A_ARG_TYPE_Result", "int")],
        )
    return None


# -- SOAP -------------------------------------------------------------------------------------


class SoapError(Exception):
    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code, self.text = code, text


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_soap(body: bytes) -> tuple[str, dict[str, str]]:
    """(actie, argumenten) uit een SOAP-verzoek. Geen DTD's of entiteiten: die weigert de parser
    hier niet zelf, dus weigeren we ze vooraf."""
    if len(body) > MAX_SOAP or b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise SoapError(402, "Invalid Args")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise SoapError(402, "Invalid Args") from e
    found = next((el for el in root.iter() if _local(el.tag) == "Body"), None)
    if found is None or len(found) == 0:
        raise SoapError(401, "Invalid Action")
    action = found[0]
    return _local(action.tag), {_local(a.tag): (a.text or "") for a in action}


def soap_reply(service: str, action: str, values: list[tuple[str, str | int]]) -> str:
    inner = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in values)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        f'<u:{action}Response xmlns:u="{service}">{inner}</u:{action}Response>'
        "</s:Body></s:Envelope>"
    )


def soap_fault(code: int, text: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><s:Fault>'
        "<faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>"
        '<UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
        f"<errorCode>{code}</errorCode><errorDescription>{escape(text)}</errorDescription>"
        "</UPnPError></detail></s:Fault></s:Body></s:Envelope>"
    )


def event_body(values: list[tuple[str, str | int]]) -> str:
    props = "".join(f"<e:property><{k}>{escape(str(v))}</{k}></e:property>" for k, v in values)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0">{props}</e:propertyset>'
    )


# -- DIDL-Lite --------------------------------------------------------------------------------


@dataclass
class Res:
    url: str
    mime: str
    size: int | None = None
    duration_ms: int | None = None
    resolution: str | None = None
    bitrate: int | None = None  # bytes per seconde (UPnP), niet bits
    channels: int | None = None
    sample_rate: int | None = None
    features: str = FEATURES


@dataclass
class Obj:
    """Eén object in de boom: een map (container) of iets om af te spelen (item)."""

    id: str
    parent: str
    title: str
    upnp_class: str
    container: bool = False
    child_count: int | None = None
    res: list[Res] = field(default_factory=list)
    art: str | None = None
    artist: str | None = None
    album: str | None = None
    track: int | None = None
    date: str | None = None
    genre: str | None = None
    description: str | None = None
    subtitle: str | None = None  # adres van een .srt (Samsung: sec:CaptionInfoEx)


def duration(ms: int) -> str:
    seconds, milli = divmod(max(0, int(ms)), 1000)
    hours, rest = divmod(seconds, 3600)
    minutes, sec = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{sec:02d}.{milli:03d}"


def _el(tag: str, value: object | None, attrs: str = "") -> str:
    if value is None or value == "":
        return ""
    return f"<{tag}{attrs}>{escape(str(value))}</{tag}>"


def _res(r: Res) -> str:
    attrs = [f"protocolInfo={quoteattr(f'http-get:*:{r.mime}:{r.features}')}"]
    if r.size is not None:
        attrs.append(f'size="{int(r.size)}"')
    if r.duration_ms:
        attrs.append(f'duration="{duration(r.duration_ms)}"')
    if r.resolution:
        attrs.append(f"resolution={quoteattr(r.resolution)}")
    if r.bitrate:
        attrs.append(f'bitrate="{int(r.bitrate)}"')
    if r.channels:
        attrs.append(f'nrAudioChannels="{int(r.channels)}"')
    if r.sample_rate:
        attrs.append(f'sampleFrequency="{int(r.sample_rate)}"')
    return f"<res {' '.join(attrs)}>{escape(r.url)}</res>"


def _obj(o: Obj) -> str:
    inner = [
        _el("dc:title", o.title or "?"),
        _el("upnp:class", o.upnp_class),
        _el("dc:creator", o.artist),
        _el("upnp:artist", o.artist),
        _el("upnp:album", o.album),
        _el("upnp:originalTrackNumber", o.track),
        _el("dc:date", o.date),
        _el("upnp:genre", o.genre),
        _el("dc:description", o.description),
    ]
    if o.art:
        inner.append(
            f'<upnp:albumArtURI dlna:profileID="JPEG_TN">{escape(o.art)}</upnp:albumArtURI>'
        )
    if o.subtitle:
        inner.append(
            '<sec:CaptionInfoEx sec:type="srt">' + escape(o.subtitle) + "</sec:CaptionInfoEx>"
        )
    inner.extend(_res(r) for r in o.res)
    if o.subtitle:
        inner.append(f'<res protocolInfo="http-get:*:text/srt:*">{escape(o.subtitle)}</res>')
    ident = f'id={quoteattr(o.id)} parentID={quoteattr(o.parent)} restricted="1"'
    if o.container:
        count = f' childCount="{o.child_count}"' if o.child_count is not None else ""
        return f'<container {ident}{count} searchable="0">{"".join(inner)}</container>'
    return f"<item {ident}>{''.join(inner)}</item>"


def didl(objects: list[Obj]) -> str:
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/" '
        'xmlns:sec="http://www.sec.co.kr/">' + "".join(_obj(o) for o in objects) + "</DIDL-Lite>"
    )
