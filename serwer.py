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
    return f"; {final_comp}, {final_nadl}"import http.server
import json
import urllib.parse
import urllib.request
import math
import os


def wgs84_to_puwg92(lat, lng):
    L0 = 19.0 * math.pi / 180.0
    m0 = 0.9993
    x0 = 500000.0
    y0 = -5300000.0
    a = 6378137.0
    e_sq = 0.00669438002290

    fi = lat * math.pi / 180.0
    lambda_val = lng * math.pi / 180.0
    N = a / math.sqrt(1 - e_sq * math.sin(fi) ** 2)
    t = math.tan(fi)
    eta_sq = (e_sq / (1 - e_sq)) * math.cos(fi) ** 2
    l = lambda_val - L0

    A0 = 1 - (e_sq / 4) - (3 * e_sq ** 2 / 64) - (5 * e_sq ** 3 / 256)
    A2 = (3 / 8) * (e_sq + (e_sq ** 2 / 4) + (15 * e_sq ** 3 / 128))
    A4 = (15 / 256) * (e_sq ** 2 + (3 * e_sq ** 3 / 4))
    A6 = (35 * e_sq ** 3 / 3072)
    S = a * (A0 * fi - A2 * math.sin(2 * fi) + A4 * math.sin(4 * fi) - A6 * math.sin(6 * fi))

    x92 = m0 * (N * math.cos(fi) * l + (N / 6) * math.cos(fi) ** 3 * (1 - t ** 2 + eta_sq) * l ** 3 + (
                N / 120) * math.cos(fi) ** 5 * (
                            5 - 18 * t ** 2 + t ** 4 + 14 * eta_sq - 58 * eta_sq * t ** 2) * l ** 5) + x0
    y92 = m0 * (S + (N / 2) * math.sin(fi) * math.cos(fi) * l ** 2 + (N / 24) * math.sin(fi) * math.cos(fi) ** 3 * (
                5 - t ** 2 + 9 * eta_sq + 4 * eta_sq ** 2) * l ** 4 + (N / 720) * math.sin(fi) * math.cos(fi) ** 5 * (
                            61 - 58 * t ** 2 + t ** 4 + 270 * eta_sq - 330 * eta_sq * t ** 2) * l ** 6) + y0
    return round(x92, 2), round(y92, 2)


def get_nadlesnictwo_address(target_name):
    if not target_name:
        return ""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    txt_path = os.path.join(script_dir, 'nadlesnictwo.txt')
    if not os.path.exists(txt_path):
        txt_path = 'nadlesnictwo.txt'

    if not os.path.exists(txt_path):
        return ""

    try:
        with open(txt_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = line.split(';')
                if len(parts) >= 3:
                    name = parts[0].strip()
                    if name.lower() == target_name.strip().lower():
                        street = parts[1].strip()
                        city_code = parts[2].strip()
                        return f"{street}, {city_code}"
    except Exception as e:
        print("Błąd odczytu nadlesnictwo.txt:", e, flush=True)
    return ""


def get_and_increment_visits():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    txt_path = os.path.join(script_dir, 'visits.txt')
    count = 0
    if os.path.exists(txt_path):
        try:
            with open(txt_path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content.isdigit():
                    count = int(content)
        except Exception:
            pass
    count += 1
    try:
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(str(count))
    except Exception as e:
        print("Błąd zapisu odwiedzin:", e, flush=True)
    return count


def get_current_visits():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    txt_path = os.path.join(script_dir, 'visits.txt')
    count = 0
    if os.path.exists(txt_path):
        try:
            with open(txt_path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content.isdigit():
                    count = int(content)
        except Exception:
            pass
    return count


class GeoHandler(http.server.SimpleHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path.rstrip('/')

        if path == '/api/hit':
            visits = get_and_increment_visits()
            response_data = {"visits": visits}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode('utf-8'))
            return

        if path == '/api/stats':
            visits = get_current_visits()
            response_data = {"total_visits": visits}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode('utf-8'))
            return

        if path == '/api/nadlesnictwo':
            query_params = urllib.parse.parse_qs(parsed_url.query)
            target_name = query_params.get('name', [''])[0]
            address = get_nadlesnictwo_address(target_name)
            response_data = {"name": target_name, "address": address}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode('utf-8'))
            return

        if path == '/api/check':
            query_params = urllib.parse.parse_qs(parsed_url.query)
            try:
                lat = float(query_params['lat'][0])
                lng = float(query_params['lng'][0])

                x92, y92 = wgs84_to_puwg92(lat, lng)

                uldk_url = f"https://uldk.gugik.gov.pl/?request=GetParcelByXY&xy={x92},{y92}&result=id,geom_wkt&srid=4326"
                req = urllib.request.urlopen(uldk_url, timeout=10)
                uldk_text = req.read().decode('utf-8')

                parcel_id = None
                wkt_geom = None
                for line in uldk_text.split('\n'):
                    line = line.strip()
                    if not line or line == '0' or line.startswith('-'):
                        continue
                    if '|' in line:
                        parts = line.split('|')
                        if len(parts) >= 2:
                            parcel_id = parts[0].strip()
                            wkt_geom = parts[1].strip()
                            break

                response_data = {
                    "parcelId": parcel_id,
                    "wkt": wkt_geom,
                    "forestSuffix": ""
                }

                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(json.dumps(response_data, ensure_ascii=False).encode('utf-8'))
            except Exception as ex:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(str(ex).encode('utf-8'))
        else:
            super().do_GET()


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    server_address = ('0.0.0.0', port)
    httpd = http.server.HTTPServer(server_address, GeoHandler)
    print(f"Serwer uruchomiony na porcie {port}", flush=True)
    httpd.serve_forever()
