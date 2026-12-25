import json
import math
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import resolve_db_path

_DIR_LOCK = threading.Lock()
_CATALOG_CACHE: Dict[str, Tuple[Tuple[int, int], List[Tuple[str, str, Dict[str, str]]]]] = {}
_SEARCH_CACHE: Dict[Tuple[str, Tuple[int, int], str, int], List[Dict[str, str]]] = {}
_TTL_CACHE: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}


def _ttl_get(key: Tuple[Any, ...], ttl_seconds: float = 120.0) -> Optional[Any]:
    now = time.monotonic()
    with _DIR_LOCK:
        item = _TTL_CACHE.get(key)
        if item is None:
            return None
        ts, val = item
        if now - ts > ttl_seconds:
            _TTL_CACHE.pop(key, None)
            return None
        return val


def _ttl_set(key: Tuple[Any, ...], val: Any, max_entries: int = 256) -> None:
    now = time.monotonic()
    with _DIR_LOCK:
        if len(_TTL_CACHE) >= max_entries:
            oldest_key = next(iter(_TTL_CACHE))
            _TTL_CACHE.pop(oldest_key, None)
        _TTL_CACHE[key] = (now, val)


def _get_catalog_index(resolved: Path) -> Tuple[Tuple[int, int], List[Tuple[str, str, Dict[str, str]]]]:
    st = resolved.stat()
    sig = (st.st_mtime_ns, st.st_size)
    db_key = str(resolved)
    with _DIR_LOCK:
        cached = _CATALOG_CACHE.get(db_key)
        if cached is not None and cached[0] == sig:
            return cached

    with closing(sqlite3.connect(db_key, timeout=15.0)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT brand_name, brand_lower, generic_name, generic_lower, strength, dosage_form, manufacturer, price_info, source
            FROM medicines
            ORDER BY brand_name ASC
            """
        ).fetchall()

    items: List[Tuple[str, str, Dict[str, str]]] = [
        (
            (r["brand_lower"] or "").lower(),
            (r["generic_lower"] or "").lower(),
            {
                "brand_name": r["brand_name"] or "",
                "generic_name": r["generic_name"] or "",
                "strength": r["strength"] or "",
                "dosage_form": r["dosage_form"] or "",
                "manufacturer": r["manufacturer"] or "",
                "price_info": r["price_info"] or "",
                "source": r["source"] or "BD",
            },
        )
        for r in rows
    ]

    with _DIR_LOCK:
        _CATALOG_CACHE[db_key] = (sig, items)
        # Clear stale query cache entries for this DB
        for k in [k for k in _SEARCH_CACHE if k[0] == db_key]:
            _SEARCH_CACHE.pop(k, None)
        return _CATALOG_CACHE[db_key]

EMERGENCY_HOTLINES: List[Dict[str, str]] = [
    {
        "number": "999",
        "title": "National Emergency Service",
        "scope": "24/7 Toll-Free (Bangladesh)",
        "details": "Immediate dispatch for Ambulance, Fire Service, and Police emergencies.",
    },
    {
        "number": "16263",
        "title": "Shastho Batayon (DGHS Health Helpline)",
        "scope": "24/7 Ministry of Health (Bangladesh)",
        "details": "MBBS doctor phone consultation plus hospital, ambulance, and blood bank info.",
    },
]

CITY_PRESETS: Dict[str, Dict[str, Any]] = {
    "dhaka": {"label": "Dhaka (Central)", "lat": 23.8103, "lon": 90.4125},
    "chattogram": {"label": "Chattogram", "lat": 22.3569, "lon": 91.7832},
    "sylhet": {"label": "Sylhet", "lat": 24.8949, "lon": 91.8687},
    "rajshahi": {"label": "Rajshahi", "lat": 24.3745, "lon": 88.6042},
    "khulna": {"label": "Khulna", "lat": 22.8456, "lon": 89.5403},
    "barishal": {"label": "Barishal", "lat": 22.7010, "lon": 90.3535},
    "rangpur": {"label": "Rangpur", "lat": 25.7439, "lon": 89.2752},
    "mymensingh": {"label": "Mymensingh", "lat": 24.7471, "lon": 90.4203},
    "bhubaneswar": {"label": "Bhubaneswar", "lat": 20.2961, "lon": 85.8245},
    "kolkata": {"label": "Kolkata", "lat": 22.5726, "lon": 88.3639},
    "delhi": {"label": "New Delhi", "lat": 28.6139, "lon": 77.2090},
    "mumbai": {"label": "Mumbai", "lat": 19.0760, "lon": 72.8777},
    "bengaluru": {"label": "Bengaluru", "lat": 12.9716, "lon": 77.5946},
    "hyderabad": {"label": "Hyderabad", "lat": 17.3850, "lon": 78.4867},
    "chennai": {"label": "Chennai", "lat": 13.0827, "lon": 80.2707},
}

COMMON_LAB_TESTS: List[Dict[str, str]] = [
    {
        "name": "CBC (Complete Blood Count)",
        "sample": "Blood",
        "prep": "No fasting required",
        "purpose": "Checks hemoglobin (anemia), white blood cells (infection), and platelets.",
        "note": "Check exact fee with your local hospital or diagnostic center.",
    },
    {
        "name": "Fasting Blood Glucose (FBS)",
        "sample": "Blood",
        "prep": "8–12 hours overnight fasting (plain water allowed)",
        "purpose": "Measures baseline blood sugar for diabetes screening or monitoring.",
        "note": "Often paired with 2-hour post-meal (2HABF) blood sugar.",
    },
    {
        "name": "HbA1c (Glycated Hemoglobin)",
        "sample": "Blood",
        "prep": "No fasting required",
        "purpose": "Shows average blood sugar control over the past 2–3 months.",
        "note": "Check exact fee with your local hospital or diagnostic center.",
    },
    {
        "name": "Lipid Profile",
        "sample": "Blood",
        "prep": "9–12 hours fasting usually recommended (water allowed)",
        "purpose": "Measures total cholesterol, LDL, HDL, and triglycerides.",
        "note": "Confirm with your doctor whether fasting is needed.",
    },
    {
        "name": "Serum Creatinine (Kidney Function)",
        "sample": "Blood",
        "prep": "No fasting required (avoid heavy exercise right before test)",
        "purpose": "Assesses kidney filtration health and eGFR.",
        "note": "Check exact fee with your local hospital or diagnostic center.",
    },
    {
        "name": "SGPT / ALT & Liver Function (LFT)",
        "sample": "Blood",
        "prep": "Often done fasting; confirm with lab",
        "purpose": "Checks liver enzymes and bilirubin levels.",
        "note": "Check exact fee with your local hospital or diagnostic center.",
    },
    {
        "name": "TSH (Thyroid Stimulating Hormone)",
        "sample": "Blood",
        "prep": "No fasting required (morning preferred if taking thyroid medicine)",
        "purpose": "Screens for hypothyroidism or hyperthyroidism.",
        "note": "Take thyroid tablets after the blood draw if advised by your doctor.",
    },
    {
        "name": "Urine R/E (Routine Examination)",
        "sample": "Urine (midstream clean-catch)",
        "prep": "Collect midstream sample in a sterile lab container",
        "purpose": "Screens for urinary tract infection (UTI), sugar, or protein.",
        "note": "Deliver sample promptly to the lab.",
    },
    {
        "name": "Dengue NS1 Antigen",
        "sample": "Blood",
        "prep": "No fasting required",
        "purpose": "Detects dengue virus early (most useful in days 1–5 of fever).",
        "note": "Often checked alongside CBC platelet monitoring.",
    },
    {
        "name": "ECG (Electrocardiogram)",
        "sample": "Surface chest/limb leads",
        "prep": "No fasting required; wear comfortable clothing",
        "purpose": "Records heart electrical rhythm and checks acute cardiac changes.",
        "note": "Available at most clinics and emergency departments.",
    },
    {
        "name": "Chest X-Ray (PA View)",
        "sample": "Imaging",
        "prep": "Remove metal jewelry/buttons around chest; inform technician if pregnant",
        "purpose": "Evaluates lungs, airways, and heart silhouette.",
        "note": "Always share pregnancy status before X-ray imaging.",
    },
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def search_lab_tests(query: str = "") -> List[Dict[str, str]]:
    q = str(query or "").strip().lower()
    if not q:
        return list(COMMON_LAB_TESTS)
    return [
        t
        for t in COMMON_LAB_TESTS
        if q in t["name"].lower()
        or q in t["sample"].lower()
        or q in t["purpose"].lower()
        or q in t["prep"].lower()
    ]


def search_bd_medicines(
    query: str,
    *,
    db_path: Optional[Path] = None,
    limit: int = 25,
) -> List[Dict[str, str]]:
    """Search the local Bangladesh DGDA+MedEx SQLite medicine catalog by brand or generic."""
    q = str(query or "").strip().lower()
    if len(q) < 2:
        return []
    resolved = Path(db_path) if db_path is not None else resolve_db_path()
    if not resolved.is_file():
        return []

    lim = max(1, min(60, int(limit)))
    sig, items = _get_catalog_index(resolved)
    cache_key = (str(resolved), sig, q, lim)
    with _DIR_LOCK:
        hit = _SEARCH_CACHE.get(cache_key)
        if hit is not None:
            return [dict(item) for item in hit]

    b0: List[Dict[str, str]] = []
    b1: List[Dict[str, str]] = []
    b2: List[Dict[str, str]] = []
    b3: List[Dict[str, str]] = []

    for b_low, g_low, rec in items:
        if b_low == q:
            b0.append(rec)
        elif b_low.startswith(q):
            b1.append(rec)
        elif g_low.startswith(q):
            b2.append(rec)
        elif q in b_low or q in g_low:
            b3.append(rec)

    results = (b0 + b1 + b2 + b3)[:lim]
    with _DIR_LOCK:
        if len(_SEARCH_CACHE) >= 512:
            _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)), None)
        _SEARCH_CACHE[cache_key] = results
    return [dict(item) for item in results]


def _nominatim_nearby_fallback(
    lat_f: float,
    lon_f: float,
    kind_clean: str,
    radius_m: int,
    limit: int,
    timeout: float = 6.0,
) -> List[Dict[str, Any]]:
    """Fast fallback via OpenStreetMap Nominatim bounded search when Overpass is busy."""
    d_lat = max(0.015, (radius_m / 111000.0) * 1.15)
    cos_lat = max(0.2, math.cos(math.radians(lat_f)))
    d_lon = max(0.015, (radius_m / (111000.0 * cos_lat)) * 1.15)
    viewbox = f"{lon_f - d_lon:.5f},{lat_f + d_lat:.5f},{lon_f + d_lon:.5f},{lat_f - d_lat:.5f}"

    queries = (
        ["[pharmacy]"]
        if kind_clean == "pharmacy"
        else (["[hospital]", "[clinic]"] if kind_clean == "hospital" else ["[hospital]", "[pharmacy]", "[clinic]"])
    )

    places: List[Dict[str, Any]] = []
    seen = set()
    for q in queries:
        qs = urllib.parse.urlencode(
            {
                "q": q,
                "format": "json",
                "bounded": "1",
                "viewbox": viewbox,
                "limit": str(limit),
                "addressdetails": "1",
            }
        )
        req = urllib.request.Request(
            f"https://nominatim.openstreetmap.org/search?{qs}",
            headers={"User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                items = json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue

        clean_q = q.strip("[]")
        for item in items or []:
            try:
                p_lat = float(item["lat"])
                p_lon = float(item["lon"])
            except (KeyError, ValueError, TypeError):
                continue
            display = str(item.get("display_name") or "").strip()
            name = str(item.get("name") or (display.split(",")[0] if display else "")).strip()
            if not name:
                continue
            dedup_key = (name.lower(), round(p_lat, 4), round(p_lon, 4))
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            addr = ", ".join(p.strip() for p in display.split(",")[1:4] if p.strip())
            dist = round(_haversine_km(lat_f, lon_f, p_lat, p_lon), 2)
            places.append(
                {
                    "name": name,
                    "amenity": str(item.get("type") or clean_q),
                    "distance_km": dist,
                    "address": addr,
                    "phone": "",
                    "opening_hours": "",
                    "lat": p_lat,
                    "lon": p_lon,
                    "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                    "osm_url": f"https://www.openstreetmap.org/?mlat={p_lat}&mlon={p_lon}#map=17/{p_lat}/{p_lon}",
                }
            )
    places.sort(key=lambda item: item["distance_km"])
    return places[:limit]


def _photon_nearby_fallback(
    lat_f: float,
    lon_f: float,
    kind_clean: str,
    radius_m: int,
    limit: int,
    timeout: float = 5.0,
) -> List[Dict[str, Any]]:
    """Fast fallback via Komoot Photon OSM API using tag + bbox filtering."""
    d_lat = max(0.035, (radius_m / 111000.0) * 1.6)
    cos_lat = max(0.2, math.cos(math.radians(lat_f)))
    d_lon = max(0.035, (radius_m / (111000.0 * cos_lat)) * 1.6)
    bbox = f"{lon_f - d_lon:.5f},{lat_f - d_lat:.5f},{lon_f + d_lon:.5f},{lat_f + d_lat:.5f}"

    tag_queries = (
        [("amenity:pharmacy", "pharmacy")]
        if kind_clean == "pharmacy"
        else (
            [("amenity:hospital", "hospital"), ("amenity:clinic", "clinic")]
            if kind_clean == "hospital"
            else [("amenity:hospital", "hospital"), ("amenity:pharmacy", "pharmacy"), ("amenity:clinic", "clinic")]
        )
    )

    max_km = max(radius_m / 1000.0 * 1.6, 8.0)
    places: List[Dict[str, Any]] = []
    seen = set()

    for osm_tag, q in tag_queries:
        qs = urllib.parse.urlencode(
            {
                "q": q,
                "osm_tag": osm_tag,
                "lat": f"{lat_f:.5f}",
                "lon": f"{lon_f:.5f}",
                "bbox": bbox,
                "limit": str(limit),
            }
        )
        req = urllib.request.Request(
            f"https://photon.komoot.io/api/?{qs}",
            headers={"User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue

        for feat in data.get("features") or []:
            coords = (feat.get("geometry") or {}).get("coordinates") or []
            props = feat.get("properties") or {}
            if len(coords) < 2:
                continue
            try:
                p_lon = float(coords[0])
                p_lat = float(coords[1])
            except (ValueError, TypeError):
                continue
            name = str(props.get("name") or "").strip()
            if not name:
                continue
            dist = round(_haversine_km(lat_f, lon_f, p_lat, p_lon), 2)
            if dist > max_km:
                continue
            dedup_key = (name.lower(), round(p_lat, 4), round(p_lon, 4))
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            addr_parts = [
                props.get("street"),
                props.get("district") or props.get("locality"),
                props.get("city"),
            ]
            addr = ", ".join(str(p).strip() for p in addr_parts if p)
            amenity = str(props.get("osm_value") or q)
            places.append(
                {
                    "name": name,
                    "amenity": amenity,
                    "distance_km": dist,
                    "address": addr,
                    "phone": "",
                    "opening_hours": "",
                    "lat": p_lat,
                    "lon": p_lon,
                    "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                    "osm_url": f"https://www.openstreetmap.org/?mlat={p_lat}&mlon={p_lon}#map=17/{p_lat}/{p_lon}",
                }
            )
    places.sort(key=lambda item: item["distance_km"])
    return places[:limit]


def _geoapify_nearby_places(
    lat_f: float,
    lon_f: float,
    kind_clean: str,
    radius_m: int,
    limit: int,
    timeout: float = 5.0,
) -> List[Dict[str, Any]]:
    """Optional Geoapify Places lookup when GEOAPIFY_API_KEY is configured in environment."""
    api_key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not api_key:
        return []
    categories = (
        "healthcare.pharmacy"
        if kind_clean == "pharmacy"
        else (
            "healthcare.hospital,healthcare.clinic_or_praxis"
            if kind_clean == "hospital"
            else "healthcare.pharmacy,healthcare.hospital,healthcare.clinic_or_praxis"
        )
    )
    qs = urllib.parse.urlencode(
        {
            "categories": categories,
            "filter": f"circle:{lon_f},{lat_f},{radius_m}",
            "bias": f"proximity:{lon_f},{lat_f}",
            "limit": str(limit),
            "apiKey": api_key,
        }
    )
    req = urllib.request.Request(
        f"https://api.geoapify.com/v2/places?{qs}",
        headers={"User-Agent": "MediCare-CareFinder/2.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    places: List[Dict[str, Any]] = []
    for feat in data.get("features") or []:
        props = feat.get("properties") or {}
        p_lat = props.get("lat")
        p_lon = props.get("lon")
        name = str(props.get("name") or "").strip()
        if p_lat is None or p_lon is None or not name:
            continue
        p_lat = float(p_lat)
        p_lon = float(p_lon)
        cats = props.get("categories") or []
        amenity = "pharmacy" if any("pharmacy" in c for c in cats) else "hospital"
        dist = round(_haversine_km(lat_f, lon_f, p_lat, p_lon), 2)
        addr = str(props.get("address_line2") or props.get("formatted") or "").strip()
        places.append(
            {
                "name": name,
                "amenity": amenity,
                "distance_km": dist,
                "address": addr,
                "phone": str((props.get("contact") or {}).get("phone") or "").strip(),
                "opening_hours": str(props.get("opening_hours") or "").strip(),
                "lat": p_lat,
                "lon": p_lon,
                "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                "osm_url": f"https://www.openstreetmap.org/?mlat={p_lat}&mlon={p_lon}#map=17/{p_lat}/{p_lon}",
            }
        )
    places.sort(key=lambda item: item["distance_km"])
    return places[:limit]


def find_nearby_places(
    lat: float,
    lon: float,
    *,
    kind: str = "pharmacy",
    radius_m: int = 3000,
    limit: int = 15,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Query Geoapify (if key set) or OpenStreetMap Overpass + Nominatim + Photon for nearby medical facilities."""
    lat_f = float(lat)
    lon_f = float(lon)
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)) or not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
        raise ValueError("Invalid latitude/longitude coordinates.")

    rad = max(500, min(10000, int(radius_m)))
    lim = max(1, min(30, int(limit)))
    kind_clean = str(kind or "pharmacy").strip().lower()

    if kind_clean == "pharmacy":
        amenities = ["pharmacy"]
    elif kind_clean == "hospital":
        amenities = ["hospital", "clinic"]
    elif kind_clean == "all":
        amenities = ["pharmacy", "hospital", "clinic"]
    else:
        raise ValueError("kind must be 'pharmacy', 'hospital', or 'all'")

    cache_key = ("nearby", round(lat_f, 4), round(lon_f, 4), kind_clean, rad, lim)
    cached_nearby = _ttl_get(cache_key, ttl_seconds=120.0)
    if cached_nearby is not None:
        return cached_nearby

    geoapify_places = _geoapify_nearby_places(lat_f, lon_f, kind_clean, rad, lim)
    if geoapify_places:
        return {
            "places": geoapify_places,
            "source": "Geoapify Places",
            "center": {"lat": lat_f, "lon": lon_f},
            "radius_m": rad,
        }

    # Non-regex node+way query is much faster than nwr regex on Overpass
    parts = []
    for a in amenities:
        parts.append(f'node["amenity"="{a}"](around:{rad},{lat_f},{lon_f});')
        parts.append(f'way["amenity"="{a}"](around:{rad},{lat_f},{lon_f});')
    overpass_ql = f'[out:json][timeout:5];({"".join(parts)});out center {lim * 2};'

    body = urllib.parse.urlencode({"data": overpass_ql}).encode("utf-8")
    endpoints = (
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    )
    data = None
    last_exc: Optional[Exception] = None
    for endpoint in endpoints:
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "MediCare-CareFinder/2.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                break
        except Exception as exc:
            last_exc = exc

    if data is None:
        nom_places = _nominatim_nearby_fallback(lat_f, lon_f, kind_clean, rad, lim)
        if nom_places:
            return {
                "places": nom_places,
                "source": "OpenStreetMap Nominatim",
                "center": {"lat": lat_f, "lon": lon_f},
                "radius_m": rad,
            }
        photon_places = _photon_nearby_fallback(lat_f, lon_f, kind_clean, rad, lim)
        if photon_places:
            return {
                "places": photon_places,
                "source": "OpenStreetMap Photon",
                "center": {"lat": lat_f, "lon": lon_f},
                "radius_m": rad,
            }
        query_label = "pharmacies" if kind_clean == "pharmacy" else ("hospitals" if kind_clean == "hospital" else "pharmacies hospitals")
        return {
            "places": [],
            "source": "OpenStreetMap Overpass",
            "fallback_maps_url": f"https://www.google.com/maps/search/{urllib.parse.quote(query_label)}/@{lat_f},{lon_f},14z",
            "error": f"Live map directory temporarily busy ({last_exc}). Open direct search in Google Maps instead.",
        }

    places: List[Dict[str, Any]] = []
    seen = set()
    for el in data.get("elements") or []:
        tags = el.get("tags") or {}
        name = str(tags.get("name") or tags.get("name:en") or "").strip()
        if not name:
            continue
        p_lat = el.get("lat")
        p_lon = el.get("lon")
        if p_lat is None or p_lon is None:
            center = el.get("center") or {}
            p_lat = center.get("lat")
            p_lon = center.get("lon")
        if p_lat is None or p_lon is None:
            continue

        p_lat = float(p_lat)
        p_lon = float(p_lon)
        amenity = str(tags.get("amenity") or kind_clean)
        dedup_key = (name.lower(), round(p_lat, 4), round(p_lon, 4))
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        addr_parts = [
            tags.get("addr:housename"),
            tags.get("addr:street"),
            tags.get("addr:suburb") or tags.get("addr:city"),
        ]
        address = ", ".join(str(p).strip() for p in addr_parts if p)
        phone = str(tags.get("phone") or tags.get("contact:phone") or "").strip()
        hours = str(tags.get("opening_hours") or "").strip()
        dist = round(_haversine_km(lat_f, lon_f, p_lat, p_lon), 2)

        places.append(
            {
                "name": name,
                "amenity": amenity,
                "distance_km": dist,
                "address": address,
                "phone": phone,
                "opening_hours": hours,
                "lat": p_lat,
                "lon": p_lon,
                "maps_url": f"https://www.google.com/maps/search/?api=1&query={p_lat},{p_lon}",
                "osm_url": f"https://www.openstreetmap.org/?mlat={p_lat}&mlon={p_lon}#map=17/{p_lat}/{p_lon}",
            }
        )

    if not places:
        nom_places = _nominatim_nearby_fallback(lat_f, lon_f, kind_clean, rad, lim)
        if nom_places:
            return {
                "places": nom_places,
                "source": "OpenStreetMap Nominatim",
                "center": {"lat": lat_f, "lon": lon_f},
                "radius_m": rad,
            }

    places.sort(key=lambda item: item["distance_km"])
    out = {
        "places": places[:lim],
        "source": "OpenStreetMap Overpass",
        "center": {"lat": lat_f, "lon": lon_f},
        "radius_m": rad,
    }
    if out["places"]:
        _ttl_set(cache_key, out)
    return out


def detect_ip_location(timeout: float = 4.5) -> Dict[str, Any]:
    """Best-effort approximate city location via IP geolocation when browser GPS is unavailable."""
    providers = (
        ("http://ip-api.com/json/?fields=status,city,regionName,country,lat,lon", "ip-api"),
        ("https://ipwho.is/", "ipwho.is"),
        ("https://freeipapi.com/api/json", "freeipapi"),
        ("https://ipapi.co/json/", "ipapi"),
        ("https://get.geojs.io/v1/ip/geo.json", "geojs"),
    )
    fallback_country_result: Optional[Dict[str, Any]] = None
    for url, label in providers:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("success") is False or data.get("status") == "fail" or data.get("error"):
                continue
            lat = data.get("latitude") if data.get("latitude") is not None else data.get("lat")
            lon = data.get("longitude") if data.get("longitude") is not None else data.get("lon")
            if lat is None or lon is None:
                continue
            city = str(data.get("city") or data.get("cityName") or "").strip()
            region = str(data.get("region") or data.get("regionName") or "").strip()
            country = str(data.get("country") or data.get("country_name") or data.get("countryName") or "").strip()
            loc_label = ", ".join(p for p in (city, region, country) if p) or "Approximate IP Location"
            res = {
                "found": True,
                "lat": float(lat),
                "lon": float(lon),
                "label": loc_label,
                "source": label,
            }
            if city:
                return res
            if fallback_country_result is None:
                fallback_country_result = res
        except Exception:
            continue
    if fallback_country_result is not None:
        return fallback_country_result
    return {"found": False, "error": "Could not detect approximate location automatically."}


def geocode_place(query: str, *, timeout: float = 5.0) -> Dict[str, Any]:
    """Resolve a city, street, or neighborhood name to coordinates via Photon / Nominatim."""
    q = str(query or "").strip()
    if len(q) < 2:
        raise ValueError("Enter at least 2 characters for the area or city.")

    cache_key = ("geocode", q.lower())
    cached_geo = _ttl_get(cache_key, ttl_seconds=600.0)
    if cached_geo is not None:
        return cached_geo

    # Try Photon first (fast, reliable)
    try:
        qs = urllib.parse.urlencode({"q": q, "limit": "3"})
        req = urllib.request.Request(
            f"https://photon.komoot.io/api/?{qs}",
            headers={"User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            pdata = json.loads(resp.read().decode("utf-8"))
        feats = pdata.get("features") or []
        if feats:
            f0 = feats[0]
            coords = (f0.get("geometry") or {}).get("coordinates") or []
            props = f0.get("properties") or {}
            if len(coords) >= 2:
                label = ", ".join(
                    str(p).strip()
                    for p in (props.get("name"), props.get("city"), props.get("state"), props.get("country"))
                    if p
                ) or q
                out = {
                    "found": True,
                    "lat": float(coords[1]),
                    "lon": float(coords[0]),
                    "label": label,
                    "source": "OpenStreetMap Photon",
                }
                _ttl_set(cache_key, out)
                return out
    except Exception:
        pass

    qs = urllib.parse.urlencode({"q": q, "format": "json", "limit": 5})
    url = f"https://nominatim.openstreetmap.org/search?{qs}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            items = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"found": False, "error": f"Place search temporarily unavailable ({exc})."}

    if not items:
        return {"found": False, "error": f"No matching place found for '{q}'."}

    best = items[0]
    out = {
        "found": True,
        "lat": float(best["lat"]),
        "lon": float(best["lon"]),
        "label": str(best.get("display_name") or q),
        "source": "OpenStreetMap Nominatim",
    }
    _ttl_set(cache_key, out)
    return out


def reverse_geocode(lat: float, lon: float, *, timeout: float = 4.5) -> Dict[str, Any]:
    """Resolve latitude/longitude into a readable neighborhood/city label."""
    lat_f = float(lat)
    lon_f = float(lon)
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)) or not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
        raise ValueError("Invalid latitude/longitude coordinates.")

    cache_key = ("reverse", round(lat_f, 4), round(lon_f, 4))
    cached_rev = _ttl_get(cache_key, ttl_seconds=600.0)
    if cached_rev is not None:
        return cached_rev
    qs = urllib.parse.urlencode(
        {"lat": f"{lat_f:.6f}", "lon": f"{lon_f:.6f}", "format": "json", "zoom": "14"}
    )
    req = urllib.request.Request(
        f"https://nominatim.openstreetmap.org/reverse?{qs}",
        headers={"User-Agent": "Mozilla/5.0 MediCare-CareFinder/2.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        addr = data.get("address") or {}
        parts = [
            addr.get("suburb") or addr.get("neighbourhood") or addr.get("town") or addr.get("village"),
            addr.get("city") or addr.get("state_district") or addr.get("county"),
            addr.get("state"),
        ]
        label = ", ".join(str(p).strip() for p in parts if p)
        if not label:
            label = ", ".join(str(x).strip() for x in str(data.get("display_name") or "").split(",")[:3] if x.strip())
        if label:
            out = {"found": True, "label": label, "source": "OpenStreetMap Nominatim"}
            _ttl_set(cache_key, out)
            return out
    except Exception:
        pass
    return {"found": False, "label": f"{lat_f:.4f}, {lon_f:.4f}"}
