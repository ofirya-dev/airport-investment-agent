"""Live FAA National Airspace System status: ground stops, delay programs and closures.

Source: https://nasstatus.faa.gov/api/airport-status-information (public XML, no key)
This is the only live call the agent makes. It is shown to explain current conditions and is never
part of a score: one snapshot of delays says little about structural congestion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree

from airport_agent.data.http import USER_AGENT

STATUS_URL = "https://nasstatus.faa.gov/api/airport-status-information"

EventKind = Literal["ground_stop", "ground_delay_program", "delay", "closure"]

# Delay_type element -> (list element, item element, kind)
_SECTIONS: dict[str, tuple[str, str, EventKind]] = {
    "Ground Stop Programs": ("Ground_Stop_List", "Program", "ground_stop"),
    "Ground Delay Programs": ("Ground_Delay_List", "Ground_Delay", "ground_delay_program"),
    "General Arrival/Departure Delay Info": ("Arrival_Departure_Delay_List", "Delay", "delay"),
    "Airport Closures": ("Airport_Closure_List", "Airport", "closure"),
}


@dataclass(frozen=True)
class AirportEvent:
    airport: str
    kind: EventKind
    reason: str
    details: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class StatusReport:
    updated: str
    events: list[AirportEvent]

    def for_airport(self, airport: str) -> list[AirportEvent]:
        return [event for event in self.events if event.airport == airport.upper()]


def _details(item: Element) -> dict[str, str]:
    details: dict[str, str] = {}
    for child in item:
        if child.tag in {"ARPT", "Reason"}:
            continue
        if len(child):  # nested, e.g. <Arrival_Departure Type="Departure"><Min>..</Min>..
            prefix = child.get("Type", child.tag).lower()
            for leaf in child:
                details[f"{prefix}_{leaf.tag.lower()}"] = (leaf.text or "").strip()
        else:
            details[child.tag.lower()] = (child.text or "").strip()
    return details


def parse_status(xml: bytes) -> StatusReport:
    root = ElementTree.fromstring(xml)
    events: list[AirportEvent] = []
    for section in root.iter("Delay_type"):
        spec = _SECTIONS.get(section.findtext("Name", "").strip())
        if spec is None:
            continue  # unknown section types are ignored rather than guessed at
        list_tag, item_tag, kind = spec
        for item in section.iterfind(f"{list_tag}/{item_tag}"):
            events.append(
                AirportEvent(
                    airport=item.findtext("ARPT", "").strip().upper(),
                    kind=kind,
                    reason=item.findtext("Reason", "").strip(),
                    details=_details(item),
                )
            )
    return StatusReport(updated=root.findtext("Update_Time", "").strip(), events=events)


def fetch_status(client: httpx.Client | None = None, *, timeout: float = 5.0) -> StatusReport:
    """Fetch and parse the current status. Raises ``httpx.HTTPError`` on failure; callers
    decide how to degrade (the agent reports "live status unavailable")."""
    owned = client is None
    http = client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})
    try:
        response = http.get(STATUS_URL)
        response.raise_for_status()
        return parse_status(response.content)
    finally:
        if owned:
            http.close()
