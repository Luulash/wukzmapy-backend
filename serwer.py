import re
import urllib.parse
import urllib.request
import json

RDLP_COLLECTIONS = {
    "01": "RDLP_Bialystok_wydzielenia",
    "02": "RDLP_Katowice_wydzielenia",
    "03": "RDLP_Krakow_wydzielenia",
    "04": "RDLP_Krosno_wydzielenia",
    "05": "RDLP_Lublin_wydzielenia",
    "06": "RDLP_Lodz_wydzielenia",
    "07": "RDLP_Olsztyn_wydzielenia",
    "08": "RDLP_Pila_wydzielenia",
    "09": "RDLP_Poznan_wydzielenia",
    "10": "RDLP_Szczecin_wydzielenia",
    "11": "RDLP_Szczecinek_wydzielenia",
    "12": "RDLP_Torun_wydzielenia",
    "13": "RDLP_Wroclaw_wydzielenia",
    "14": "RDLP_Zielona_Gora_wydzielenia",
    "15": "RDLP_Gdansk_wydzielenia",
    "16": "RDLP_Radom_wydzielenia",
    "17": "RDLP_Warszawa_wydzielenia",
}

def _http_get_json(url: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "MapyWKZ-Backend/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def _ogc_first_feature(collection_id: str, lat: float, lng: float, delta: float = 0.00015) -> dict:
    bbox = f"{lng - delta},{lat - delta},{lng + delta},{lat + delta}"
    url = (
        f"https://ogcapi.bdl.lasy.gov.pl/collections/{urllib.parse.quote(collection_id)}/items"
        f"?f=json&bbox={urllib.parse.quote(bbox)}&limit=1"
    )
    data = _http_get_json(url)
    features = data.get("features") or []
    return features[0].get("properties") or {} if features else {}

def _extract_compartment_from_adr_for(adr_for: str) -> str:
    # Przykład: "12-24-1-01-219   -l   -00" -> oddział to 5. segment (po 4. myślniku)
    if not adr_for:
        return ""
    parts = [p.strip() for p in str(adr_for).split("-")]
    if len(parts) >= 5 and parts[4]:
        m = re.match(r"^(\d+[a-zA-Z]?)", parts[4])
        if m:
            return m.group(1)
    return ""

def _extract_nadl_from_nazwa(nazwa: str) -> str:
    # Przykład: "BDL_12_24_TORUN_2026" -> "Toruń"
    if not nazwa:
        return ""
    m = re.search(r"^BDL_\d+_\d+_([A-ZŁŚŻŹĆŃÓ_]+)_\d{4}$", str(nazwa).strip(), re.IGNORECASE)
    if m:
        raw = m.group(1).replace("_", " ").strip().lower()
        return raw.title()
    return ""

def resolve_forest_suffix_bdl(lat: float, lng: float, lookup_address_fn=None) -> str:
    nadlesnictwo = ""
    region_cd = ""
    compartment = ""

    try:
        nadl_props = _ogc_first_feature("nadlesnictwa", lat, lng, delta=0.0002)
        nadlesnictwo = str(nadl_props.get("inspectorate_name") or "").strip()
        region_cd = str(nadl_props.get("region_cd") or "").strip().zfill(2)
    except Exception:
        pass

    collection_id = RDLP_COLLECTIONS.get(region_cd)
    if collection_id:
        try:
            div_props = _ogc_first_feature(collection_id, lat, lng, delta=0.0001)
            compartment = _extract_compartment_from_adr_for(div_props.get("adr_for") or "")
            if not nadlesnictwo:
                nadlesnictwo = _extract_nadl_from_nazwa(div_props.get("nazwa") or "")
        except Exception:
            pass

    if not nadlesnictwo and not compartment:
        return ""

    final_nadl = nadlesnictwo or "Nadleśnictwo"
    final_comp = compartment or "Brak"

    address = ""
    if callable(lookup_address_fn):
        try:
            address = (lookup_address_fn(final_nadl) or "").strip()
        except Exception:
            address = ""

    if address:
        return f"; {final_comp}, {final_nadl}, {address}"
    return f"; {final_comp}, {final_nadl}"
