from __future__ import annotations

import math
import re
from typing import Any, Optional

# Built-in gazetteer: key -> (city_label, country_label, lat, lng)
# Multi-word keys and full city names are matched cleanly against normalized text;
# short hub/IATA codes are matched ONLY as standalone tokens.
CITY_GAZETTEER: dict[str, tuple[str, str, float, float]] = {
    # India — Metro & Tier-1/2 Logistics Hubs
    "mumbai": ("Mumbai", "India", 19.0760, 72.8777),
    "navi mumbai": ("Navi Mumbai", "India", 19.0330, 73.0297),
    "thane": ("Thane", "India", 19.2183, 72.9781),
    "bhiwandi": ("Bhiwandi", "India", 19.2813, 73.0483),
    "pune": ("Pune", "India", 18.5204, 73.8567),
    "chakan": ("Chakan, Pune", "India", 18.7606, 73.8636),
    "pimpri": ("Pimpri-Chinchwad", "India", 18.6298, 73.7997),
    "new delhi": ("New Delhi", "India", 28.6139, 77.2090),
    "delhi": ("Delhi", "India", 28.6139, 77.2090),
    "noida": ("Noida", "India", 28.5355, 77.3910),
    "greater noida": ("Greater Noida", "India", 28.4744, 77.5040),
    "gurgaon": ("Gurugram", "India", 28.4595, 77.0266),
    "gurugram": ("Gurugram", "India", 28.4595, 77.0266),
    "faridabad": ("Faridabad", "India", 28.4089, 77.3178),
    "ghaziabad": ("Ghaziabad", "India", 28.6692, 77.4538),
    "bengaluru": ("Bengaluru", "India", 12.9716, 77.5946),
    "bangalore": ("Bengaluru", "India", 12.9716, 77.5946),
    "hosur": ("Hosur", "India", 12.7409, 77.8253),
    "chennai": ("Chennai", "India", 13.0827, 80.2707),
    "sriperumbudur": ("Sriperumbudur", "India", 12.9675, 79.9419),
    "hyderabad": ("Hyderabad", "India", 17.3850, 78.4867),
    "secunderabad": ("Secunderabad", "India", 17.4399, 78.4983),
    "kolkata": ("Kolkata", "India", 22.5726, 88.3639),
    "calcutta": ("Kolkata", "India", 22.5726, 88.3639),
    "ahmedabad": ("Ahmedabad", "India", 23.0225, 72.5714),
    "sanand": ("Sanand, Ahmedabad", "India", 22.9918, 72.3812),
    "surat": ("Surat", "India", 21.1702, 72.8311),
    "vadodara": ("Vadodara", "India", 22.3072, 73.1812),
    "baroda": ("Vadodara", "India", 22.3072, 73.1812),
    "rajkot": ("Rajkot", "India", 22.3039, 70.8022),
    "ankleshwar": ("Ankleshwar", "India", 21.6264, 73.0152),
    "indore": ("Indore", "India", 22.7196, 75.8577),
    "rau": ("Rau, Indore", "India", 22.6376, 75.8054),
    "pithampur": ("Pithampur", "India", 22.6056, 75.6939),
    "lasudia mori": ("Lasudia Mori, Indore", "India", 22.7752, 75.9083),
    "mhow": ("Mhow, Indore", "India", 22.5524, 75.7565),
    "sanwer": ("Sanwer, Indore", "India", 22.9718, 75.8266),
    "dewas naka": ("Dewas Naka, Indore", "India", 22.7618, 75.9044),
    "dewas": ("Dewas", "India", 22.9676, 76.0534),
    "ujjain": ("Ujjain", "India", 23.1765, 75.7885),
    "sehore": ("Sehore", "India", 23.2032, 77.0844),
    "bhopal": ("Bhopal", "India", 23.2599, 77.4126),
    "jabalpur": ("Jabalpur", "India", 23.1815, 79.9864),
    "gwalior": ("Gwalior", "India", 26.2183, 78.1828),
    "jaipur": ("Jaipur", "India", 26.9124, 75.7873),
    "jodhpur": ("Jodhpur", "India", 26.2389, 73.0243),
    "udaipur": ("Udaipur", "India", 24.5854, 73.7125),
    "kota": ("Kota", "India", 25.2138, 75.8648),
    "lucknow": ("Lucknow", "India", 26.8467, 80.9462),
    "kanpur": ("Kanpur", "India", 26.4499, 80.3319),
    "agra": ("Agra", "India", 27.1767, 78.0081),
    "varanasi": ("Varanasi", "India", 25.3176, 82.9739),
    "chandigarh": ("Chandigarh", "India", 30.7333, 76.7794),
    "ludhiana": ("Ludhiana", "India", 30.9010, 75.8573),
    "amritsar": ("Amritsar", "India", 31.6340, 74.8723),
    "nagpur": ("Nagpur", "India", 21.1458, 79.0882),
    "nashik": ("Nashik", "India", 19.9975, 73.7898),
    "aurangabad": ("Aurangabad", "India", 19.8762, 75.3433),
    "kolhapur": ("Kolhapur", "India", 16.7050, 74.2433),
    "coimbatore": ("Coimbatore", "India", 11.0168, 76.9558),
    "madurai": ("Madurai", "India", 9.9252, 78.1198),
    "salem": ("Salem", "India", 11.6643, 78.1460),
    "trichy": ("Tiruchirappalli", "India", 10.7905, 78.7047),
    "kochi": ("Kochi", "India", 9.9312, 76.2673),
    "cochin": ("Kochi", "India", 9.9312, 76.2673),
    "thiruvananthapuram": ("Thiruvananthapuram", "India", 8.5241, 76.9366),
    "visakhapatnam": ("Visakhapatnam", "India", 17.6868, 83.2185),
    "vizag": ("Visakhapatnam", "India", 17.6868, 83.2185),
    "vijayawada": ("Vijayawada", "India", 16.5062, 80.6480),
    "bhubaneswar": ("Bhubaneswar", "India", 20.2961, 85.8245),
    "patna": ("Patna", "India", 25.5941, 85.1376),
    "ranchi": ("Ranchi", "India", 23.3441, 85.3096),
    "jamshedpur": ("Jamshedpur", "India", 22.8046, 86.2029),
    "raipur": ("Raipur", "India", 21.2514, 81.6296),
    "guwahati": ("Guwahati", "India", 26.1445, 91.7362),
    "dehradun": ("Dehradun", "India", 30.3165, 78.0322),
    "haridwar": ("Haridwar", "India", 29.9457, 78.1642),
    "rudrapur": ("Rudrapur", "India", 28.9875, 79.4141),
    "baddi": ("Baddi", "India", 30.9578, 76.7914),
    "goa": ("Goa", "India", 15.2993, 74.1240),
    # Global Manufacturing & Port Hubs
    "shenzhen": ("Shenzhen", "China", 22.5431, 114.0579),
    "shanghai": ("Shanghai", "China", 31.2304, 121.4737),
    "guangzhou": ("Guangzhou", "China", 23.1291, 113.2644),
    "ningbo": ("Ningbo", "China", 29.8683, 121.5440),
    "beijing": ("Beijing", "China", 39.9042, 116.4074),
    "suzhou": ("Suzhou", "China", 31.2990, 120.5853),
    "dongguan": ("Dongguan", "China", 23.0207, 113.7518),
    "taipei": ("Taipei", "Taiwan", 25.0330, 121.5654),
    "hsinchu": ("Hsinchu", "Taiwan", 24.8138, 120.9675),
    "taichung": ("Taichung", "Taiwan", 24.1477, 120.6736),
    "kaohsiung": ("Kaohsiung", "Taiwan", 22.6273, 120.3014),
    "tokyo": ("Tokyo", "Japan", 35.6762, 139.6503),
    "osaka": ("Osaka", "Japan", 34.6937, 135.5023),
    "nagoya": ("Nagoya", "Japan", 35.1815, 136.9066),
    "seoul": ("Seoul", "South Korea", 37.5665, 126.9780),
    "busan": ("Busan", "South Korea", 35.1796, 129.0756),
    "singapore": ("Singapore", "Singapore", 1.3521, 103.8198),
    "kuala lumpur": ("Kuala Lumpur", "Malaysia", 3.1390, 101.6869),
    "penang": ("Penang", "Malaysia", 5.4141, 100.3288),
    "bangkok": ("Bangkok", "Thailand", 13.7563, 100.5018),
    "ho chi minh": ("Ho Chi Minh City", "Vietnam", 10.8231, 106.6297),
    "hanoi": ("Hanoi", "Vietnam", 21.0278, 105.8342),
    "jakarta": ("Jakarta", "Indonesia", -6.2088, 106.8456),
    "dubai": ("Dubai", "UAE", 25.2048, 55.2708),
    "jebel ali": ("Jebel Ali, Dubai", "UAE", 25.0113, 55.0612),
    "abu dhabi": ("Abu Dhabi", "UAE", 24.4539, 54.3773),
    "riyadh": ("Riyadh", "Saudi Arabia", 24.7136, 46.6753),
    "frankfurt": ("Frankfurt", "Germany", 50.1109, 8.6821),
    "munich": ("Munich", "Germany", 48.1351, 11.5820),
    "stuttgart": ("Stuttgart", "Germany", 48.7758, 9.1829),
    "hamburg": ("Hamburg", "Germany", 53.5511, 9.9937),
    "rotterdam": ("Rotterdam", "Netherlands", 51.9244, 4.4777),
    "london": ("London", "UK", 51.5072, -0.1276),
    "manchester": ("Manchester", "UK", 53.4808, -2.2426),
    "paris": ("Paris", "France", 48.8566, 2.3522),
    "milan": ("Milan", "Italy", 45.4642, 9.1900),
    "new york": ("New York", "USA", 40.7128, -74.0060),
    "los angeles": ("Los Angeles", "USA", 34.0522, -118.2437),
    "chicago": ("Chicago", "USA", 41.8781, -87.6298),
    "houston": ("Houston", "USA", 29.7604, -95.3698),
    "san jose": ("San Jose", "USA", 37.3382, -121.8863),
    "san francisco": ("San Francisco", "USA", 37.7749, -122.4194),
    "seattle": ("Seattle", "USA", 47.6062, -122.3321),
    "austin": ("Austin", "USA", 30.2672, -97.7431),
    "toronto": ("Toronto", "Canada", 43.6532, -79.3832),
    "mexico city": ("Mexico City", "Mexico", 19.4326, -99.1332),
    "sao paulo": ("São Paulo", "Brazil", -23.5505, -46.6333),
}

# Short airport / warehouse codes matched ONLY as exact word/separator tokens (e.g. WH-IND-01 -> "ind")
HUB_CODE_GAZETTEER: dict[str, tuple[str, str, float, float]] = {
    "bom": ("Mumbai", "India", 19.0760, 72.8777),
    "mum": ("Mumbai", "India", 19.0760, 72.8777),
    "pnq": ("Pune", "India", 18.5204, 73.8567),
    "pun": ("Pune", "India", 18.5204, 73.8567),
    "del": ("Delhi", "India", 28.6139, 77.2090),
    "ncr": ("Delhi NCR", "India", 28.6139, 77.2090),
    "blr": ("Bengaluru", "India", 12.9716, 77.5946),
    "maa": ("Chennai", "India", 13.0827, 80.2707),
    "chn": ("Chennai", "India", 13.0827, 80.2707),
    "hyd": ("Hyderabad", "India", 17.3850, 78.4867),
    "ccu": ("Kolkata", "India", 22.5726, 88.3639),
    "kol": ("Kolkata", "India", 22.5726, 88.3639),
    "amd": ("Ahmedabad", "India", 23.0225, 72.5714),
    "ind": ("Indore", "India", 22.7196, 75.8577),
    "idr": ("Indore", "India", 22.7196, 75.8577),
    "jai": ("Jaipur", "India", 26.9124, 75.7873),
    "nag": ("Nagpur", "India", 21.1458, 79.0882),
    "cok": ("Kochi", "India", 9.9312, 76.2673),
    "lko": ("Lucknow", "India", 26.8467, 80.9462),
    "bho": ("Bhopal", "India", 23.2599, 77.4126),
    "st": ("Surat", "India", 21.1702, 72.8311),
    "bdq": ("Vadodara", "India", 22.3072, 73.1812),
    "pat": ("Patna", "India", 25.5941, 85.1376),
    "bbi": ("Bhubaneswar", "India", 20.2961, 85.8245),
    "vtz": ("Visakhapatnam", "India", 17.6868, 83.2185),
    "cjb": ("Coimbatore", "India", 11.0168, 76.9558),
    "szx": ("Shenzhen", "China", 22.5431, 114.0579),
    "sha": ("Shanghai", "China", 31.2304, 121.4737),
    "tpe": ("Taipei", "Taiwan", 25.0330, 121.5654),
    "sin": ("Singapore", "Singapore", 1.3521, 103.8198),
    "dxb": ("Dubai", "UAE", 25.2048, 55.2708),
    "fra": ("Frankfurt", "Germany", 50.1109, 8.6821),
    "lax": ("Los Angeles", "USA", 34.0522, -118.2437),
    "jfk": ("New York", "USA", 40.7128, -74.0060),
}

COUNTRY_CENTROIDS: dict[str, tuple[str, float, float]] = {
    "india": ("India", 21.1458, 79.0882),
    "china": ("China", 31.2304, 121.4737),
    "taiwan": ("Taiwan", 25.0330, 121.5654),
    "japan": ("Japan", 35.6762, 139.6503),
    "south korea": ("South Korea", 37.5665, 126.9780),
    "korea": ("South Korea", 37.5665, 126.9780),
    "singapore": ("Singapore", 1.3521, 103.8198),
    "malaysia": ("Malaysia", 3.1390, 101.6869),
    "thailand": ("Thailand", 13.7563, 100.5018),
    "vietnam": ("Vietnam", 10.8231, 106.6297),
    "indonesia": ("Indonesia", -6.2088, 106.8456),
    "uae": ("UAE", 25.2048, 55.2708),
    "germany": ("Germany", 50.1109, 8.6821),
    "netherlands": ("Netherlands", 51.9244, 4.4777),
    "uk": ("UK", 51.5072, -0.1276),
    "united kingdom": ("UK", 51.5072, -0.1276),
    "france": ("France", 48.8566, 2.3522),
    "italy": ("Italy", 45.4642, 9.1900),
    "usa": ("USA", 39.8283, -98.5795),
    "united states": ("USA", 39.8283, -98.5795),
    "canada": ("Canada", 43.6532, -79.3832),
    "mexico": ("Mexico", 19.4326, -99.1332),
    "brazil": ("Brazil", -23.5505, -46.6333),
}


def _valid_coord(lat: Any, lng: Any) -> Optional[tuple[float, float]]:
    try:
        la = float(lat)
        ln = float(lng)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(la) and math.isfinite(ln)):
        return None
    if abs(la) < 1e-6 and abs(ln) < 1e-6:
        return None
    if -90.0 <= la <= 90.0 and -180.0 <= ln <= 180.0:
        return (round(la, 6), round(ln, 6))
    return None


def _match_text(text: str, allow_country: bool = False) -> Optional[tuple[str, str, float, float, str]]:
    raw = (text or "").strip()
    if not raw:
        return None
    low = re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()
    tokens = [tok for tok in low.split() if tok]
    if not tokens:
        return None

    # 1. Exact/phrase city match (longest phrase first so "navi mumbai" beats "mumbai")
    padded = f" {low} "
    for key in sorted(CITY_GAZETTEER.keys(), key=len, reverse=True):
        if f" {key} " in padded:
            c_name, country, la, ln = CITY_GAZETTEER[key]
            return c_name, country, la, ln, "city_match"

    # 2. Standalone warehouse/airport hub codes (e.g. WH-IND-01 -> "ind")
    for tok in tokens:
        if tok in HUB_CODE_GAZETTEER:
            c_name, country, la, ln = HUB_CODE_GAZETTEER[tok]
            return c_name, country, la, ln, "city_match"

    # 3. Country match if requested
    if allow_country:
        for key in sorted(COUNTRY_CENTROIDS.keys(), key=len, reverse=True):
            if f" {key} " in padded:
                country, la, ln = COUNTRY_CENTROIDS[key]
                return country, country, la, ln, "country_match"

    return None


def resolve_location_coords(
    *,
    name: str = "",
    code: str = "",
    city: str = "",
    country: str = "",
    lat: Any = None,
    lng: Any = None,
    fallback_coords: Optional[tuple[float, float]] = None,
    try_live_geocode: bool = False,
) -> dict[str, Any]:
    """
    Resolve geographic coordinates deterministically from explicit coordinates,
    city/hub names, warehouse codes, or optional cached geocoding.
    """
    explicit = _valid_coord(lat, lng)
    if explicit is not None:
        return {
            "city": city or name or code or "Pinned Location",
            "country": country or "India",
            "lat": explicit[0],
            "lng": explicit[1],
            "coordinate_source": "exact",
        }

    # Check explicit city field first, then name, then code
    for candidate in (city, f"{city} {country}".strip(), name, code):
        hit = _match_text(candidate, allow_country=False)
        if hit:
            c_name, c_country, la, ln, src = hit
            return {
                "city": c_name,
                "country": country or c_country,
                "lat": la,
                "lng": ln,
                "coordinate_source": src,
            }

    # Try live Nominatim / Google Maps geocoder only when an explicit non-generic city was provided
    clean_city = (city or "").strip()
    if try_live_geocode and clean_city and clean_city.lower() not in ("india", "unknown", "main", "n/a"):
        try:
            from ..services.integrations import geocode_address

            query = f"{clean_city}, {country}".strip(", ") if country else clean_city
            geo = geocode_address(query)
            coords = _valid_coord(geo.get("lat"), geo.get("lng"))
            if coords is not None:
                return {
                    "city": clean_city,
                    "country": country or "",
                    "lat": coords[0],
                    "lng": coords[1],
                    "coordinate_source": "geocoded",
                }
        except Exception:
            pass

    # Check country centroid before falling back
    for candidate in (country, city, name):
        hit = _match_text(candidate, allow_country=True)
        if hit:
            c_name, c_country, la, ln, src = hit
            return {
                "city": clean_city or c_name,
                "country": country or c_country,
                "lat": la,
                "lng": ln,
                "coordinate_source": src,
            }

    if fallback_coords is not None:
        fb = _valid_coord(fallback_coords[0], fallback_coords[1])
        if fb is not None:
            return {
                "city": clean_city or name or code or "Regional Hub",
                "country": country or "India",
                "lat": fb[0],
                "lng": fb[1],
                "coordinate_source": "estimated",
            }

    return {
        "city": clean_city or name or code or "India",
        "country": country or "India",
        "lat": 21.1458,
        "lng": 79.0882,
        "coordinate_source": "estimated",
    }
