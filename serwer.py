import json
import os
import re
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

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

_VISITS_LOCK = threading.Lock()
_VISITS_COUNT = 0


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
    if not adr_for:
        return ""
    parts = [p.strip() for p in str(adr_for).split("-")]
    if len(parts) >= 5 and parts[4]:
        m = re.match(r"^(\d+[a-zA-Z]?)", parts[4])
        if m:
            return m.group(1)
    return ""


def _extract_nadl_from_nazwa(nazwa: str) -> str:
    if not nazwa:
        return ""
    m = re.search(r"^BDL_\d+_\d+_([A-ZŁŚŻŹĆŃÓ_]+)_\d{4}$", str(nazwa).strip(), re.IGNORECASE)
    if m:
        raw = m.group(1).replace("_", " ").strip().lower()
        return raw.title()
    return ""


def _normalize_name(text: str) -> str:
    s = (text or "").strip().lower()
    if s.startswith("nadleśnictwo "):
        s = s[len("nadleśnictwo ") :].strip()
    elif s.startswith("nadlesnictwo "):
        s = s[len("nadlesnictwo ") :].strip()
    return s


def lookup_nadlesnictwo_address(name: str, filepath: str = "nadlesnictwo.txt") -> str:
    target = _normalize_name(name)
    if not target or not os.path.exists(filepath):
        return ""

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = [p.strip() for p in line.split("|")] if "|" in line else [p.strip() for p in line.split(";")]
                if len(parts) >= 2:
                    row_name = _normalize_name(parts[0])
                    row_addr = ", ".join(p for p in parts[1:] if p)
                    if row_name == target or target in row_name or row_name in target:
                        return row_addr
    except Exception as exc:
        print(f"Błąd odczytu {filepath}: {exc}", flush=True)
    return ""


def resolve_forest_suffix_bdl(lat: float, lng: float, lookup_address_fn=lookup_nadlesnictwo_address) -> str:
    nadlesnictwo = ""
    region_cd = ""
    compartment = ""

    try:
        nadl_props = _ogc_first_feature("nadlesnictwa", lat, lng, delta=0.0002)
        nadlesnictwo = str(nadl_props.get("inspectorate_name") or "").strip()
        region_cd = str(nadl_props.get("region_cd") or "").strip().zfill(2)
    except Exception as exc:
        print(f"BDL nadlesnictwa error: {exc}", flush=True)

    collection_id = RDLP_COLLECTIONS.get(region_cd)
    if collection_id:
        try:
            div_props = _ogc_first_feature(collection_id, lat, lng, delta=0.0001)
            compartment = _extract_compartment_from_adr_for(div_props.get("adr_for") or "")
            if not nadlesnictwo:
                nadlesnictwo = _extract_nadl_from_nazwa(div_props.get("nazwa") or "")
        except Exception as exc:
            print(f"BDL {collection_id} error: {exc}", flush=True)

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


def query_uldk_parcel(lat: float, lng: float) -> tuple[str, str]:
    url = (
        "https://uldk.gugik.gov.pl/"
        f"?request=GetParcelByXY&xy={lng},{lat},4326&result=teryt,geom_wkt"
    )
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    lines = [ln.strip() for ln in resp.text.splitlines() if ln.strip()]
    if not lines or lines[0] != "0" or len(lines) < 2:
        return "", ""

    payload = lines[1]
    if "|" in payload:
        parcel_id, wkt = payload.split("|", 1)
        return parcel_id.strip(), wkt.strip()
    return payload.strip(), ""


class WukzHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _set_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")

    def _send_json(self, status_code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self._set_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._set_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/health"):
            self._send_json(200, {"status": "ok"})
            return

        if path == "/api/hit":
            global _VISITS_COUNT
            with _VISITS_LOCK:
                _VISITS_COUNT += 1
                current = _VISITS_COUNT
            self._send_json(200, {"visits": current})
            return

        if path == "/api/nadlesnictwo":
            name = (params.get("name") or [""])[0]
            addr = lookup_nadlesnictwo_address(name)
            self._send_json(200, {"name": name, "address": addr})
            return

        if path == "/api/check":
            try:
                lat = float((params.get("lat") or [""])[0])
                lng = float((params.get("lng") or [""])[0])
            except ValueError:
                self._send_json(400, {"error": "Invalid lat/lng"})
                return

            try:
                parcel_id, wkt = query_uldk_parcel(lat, lng)
                forest_suffix = resolve_forest_suffix_bdl(lat, lng, lookup_nadlesnictwo_address)
                self._send_json(
                    200,
                    {
                        "parcelId": parcel_id,
                        "wkt": wkt,
                        "forestSuffix": forest_suffix,
                    },
                )
            except Exception as exc:
                print(f"/api/check error: {exc}", flush=True)
                self._send_json(500, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format, *args):
        print(f"{self.address_string()} - {format % args}", flush=True)


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), WukzHandler)
    print(f"Serwer uruchomiony na porcie {port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()import re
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
