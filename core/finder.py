# -*- coding: utf-8 -*-
"""Find an address, an intersection, or a milepost from one line of text."""

import re

# shortcut: the first "and", "&", or "at" splits an intersection. A street
# whose name contains those words has to be searched as a house number.

_MILE = re.compile(r"(?i)^(?:milepost|mile|mp)\s+([0-9]+(?:\.[0-9]+)?)(?:\s*(?:,|on)\s*|\s+)(.+)$")
_ADDRESS = re.compile(r"^(\d+)([A-Za-z])?\s+(.+)$")
_CROSSING = re.compile(r"(?i)^(.+?)\s+(?:and|&|at)\s+(.+)$")
_DROP = {"STREET", "ST", "ROAD", "RD", "AVENUE", "AVE", "AV", "DRIVE", "DR", "LANE", "LN",
         "BOULEVARD", "BLVD", "COURT", "CT", "CIRCLE", "CIR", "PLACE", "PL", "TRAIL", "TRL",
         "HIGHWAY", "HWY", "WAY", "TERRACE", "TER"}
_PREVIEW = ("MSAGComm", "ESN", "IncMuni")


def parse_query(text: str):
    """``{kind, ...}`` or None. Kinds are mile, address, and intersection."""
    text = " ".join((text or "").split())
    if not text:
        return None
    mile = _MILE.match(text)
    if mile:
        return {"kind": "mile", "mile": float(mile.group(1)), "route": mile.group(2).strip()}
    if text[0].isdigit():
        addr = _ADDRESS.match(text)
        if addr:
            return {"kind": "address", "number": int(addr.group(1)),
                    "suffix": (addr.group(2) or "").upper(), "street": addr.group(3).strip()}
        return None
    cross = _CROSSING.match(text)
    if cross:
        return {"kind": "intersection", "a": cross.group(1).strip(), "b": cross.group(2).strip()}
    return None


def loose_name(text: str) -> str:
    words = re.sub(r"[^A-Za-z0-9]+", " ", text or "").upper().split()
    kept = [word for word in words if word not in _DROP]
    return " ".join(kept or words)


def names_match(query: str, stored: str) -> bool:
    left, right = loose_name(query), loose_name(stored)
    if not left or not right:
        return False
    if left == right:
        return True
    left_words, right_words = left.split(), right.split()
    return all(word in right_words for word in left_words) or all(word in left_words for word in right_words)


def match_addresses(rows, number: int, street: str, suffix: str = ""):
    """Rows are ``(fid, number, suffix, name)``. Suffix is matched only when the query has one."""
    want = (suffix or "").upper()
    return [row for row in rows
            if row[1] == number and names_match(street, row[3]) and (not want or (row[2] or "").upper() == want)]


def match_miles(rows, mile: float, route: str):
    """
    Rows are ``(fid, mile, route)``.

    Returns ``(hits, exact)``. A mile that is not a posted whole mile uses the nearest
    marker on that road, and ``exact`` is False.
    """
    hits = [row for row in rows if names_match(route, row[2])]
    if not hits:
        return [], False
    exact = [row for row in hits if abs(float(row[1]) - float(mile)) <= 0.051]
    if exact:
        return exact, True
    nearest = min(hits, key=lambda row: abs(float(row[1]) - float(mile)))
    return [nearest], False


def match_crossings(roads, name_a: str, name_b: str):
    """Roads are ``(fid, name, geometry)``. Returns ``(fid, fid, point)`` where the two roads meet."""
    group_a = [road for road in roads if names_match(name_a, road[1])]
    skip = {road[0] for road in group_a}
    group_b = [road for road in roads if road[0] not in skip and names_match(name_b, road[1])]
    hits = []
    for fid_a, _name_a, geom_a in group_a:
        for fid_b, _name_b, geom_b in group_b:
            for point in _points_of(geom_a.intersection(geom_b)):
                hits.append((fid_a, fid_b, point))
    return hits


def preview_text(street: str, sides) -> str:
    """``sides`` is ``(side, number or None, community dict)``. Says that nothing was written."""
    bits = []
    for side, number, community in sides:
        word = "Left" if side == "L" else "Right"
        shown = "no number" if number is None else str(number)
        extra = [str(community[key]) for key in _PREVIEW if community.get(key)]
        tail = ", " + ", ".join(extra) if extra else ""
        bits.append(f"{word} {shown}{tail}")
    return f"{street or 'This road'}: {'; '.join(bits)}. Nothing was written."


def _points_of(geom):
    if geom is None or geom.isEmpty():
        return []
    kind = getattr(geom, "kind", "")
    if kind == "multipoint":
        return list(geom.pts)
    if kind == "point":
        return list(geom.pts)
    if kind == "line":
        return [geom.pts[len(geom.pts) // 2]] if geom.pts else []
    point_type = _geometry_type("Point")
    line_type = _geometry_type("Line")
    if geom.type() == point_type:
        if geom.isMultipart() and hasattr(geom, "asMultiPoint"):
            return list(geom.asMultiPoint() or [])
        return [geom.asPoint()]
    if geom.type() == line_type:
        line = geom.asPolyline() if hasattr(geom, "asPolyline") else []
        if not line and hasattr(geom, "asMultiPolyline"):
            parts = geom.asMultiPolyline() or []
            line = parts[0] if parts else []
        if line:
            return [line[len(line) // 2]]
    return []


def _geometry_type(name: str):
    from qgis.core import Qgis
    return getattr(Qgis.GeometryType, name, 0 if name == "Point" else 1)
