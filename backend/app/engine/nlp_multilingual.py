from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Optional
from zoneinfo import ZoneInfo

from ..models import BusinessProfileSchema, ProblemExtractionSchema

WEEKDAYS = {
    "monday": 0, "somvar": 0, "somwar": 0,
    "tuesday": 1, "mangalvar": 1, "mangalwar": 1,
    "wednesday": 2, "budhvar": 2, "budhwar": 2,
    "thursday": 3, "guruvar": 3, "guruwar": 3,
    "friday": 4, "shukravar": 4, "shukrawar": 4,
    "saturday": 5, "shanivar": 5, "shaniwar": 5,
    "sunday": 6, "ravivar": 6, "raviwar": 6,
}

MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Hindi Devanagari -> Hinglish/English phrase normalization (preserves numbers, SKUs, English tokens)
DEVANAGARI_MAP: list[tuple[str, str]] = [
    ("किराना दुकान", "kirana dukaan"),
    ("किराना", "kirana"),
    ("मेडिकल स्टोर", "medical store"),
    ("दवाई की दुकान", "medical store"),
    ("दवाखाना", "pharmacy"),
    ("दवाई", "dawai medicine"),
    ("दवा", "dawai medicine"),
    ("रेस्टोरेंट", "restaurant"),
    ("ढाबा", "restaurant"),
    ("बेकरी", "bakery"),
    ("कारखाना", "factory"),
    ("फैक्ट्री", "factory"),
    ("गोदाम", "godown warehouse"),
    ("थोक", "wholesaler"),
    ("किसान", "farmer"),
    ("मंडी", "mandi"),
    ("फसल", "harvest crop"),
    ("सप्लायर", "supplier"),
    ("डिलीवरी", "delivery"),
    ("ऑर्डर", "order"),
    ("स्टॉक", "stock"),
    ("आग लग गई", "aag lag gayi fire"),
    ("आग", "fire"),
    ("हड़ताल", "strike"),
    ("बाढ़", "flood"),
    ("बारिश", "rain flood"),
    ("बंद कर दी", "band kar di stopped"),
    ("बंद हो गया", "band ho gaya stopped"),
    ("बंद", "stopped"),
    ("खत्म हो जाएगा", "khatam ho jayega running out"),
    ("खत्म हो गया", "khatam ho gaya out of stock"),
    ("खत्म", "khatam out of stock"),
    ("देर", "late delay"),
    ("महंगा", "price increase"),
    ("भाव बढ़", "price increase"),
    ("त्योहार", "festival rush"),
    ("पैसे की कमी", "cash shortage"),
    ("नकद", "cash"),
    ("आटा", "atta wheat flour"),
    ("चावल", "chawal rice"),
    ("तेल", "tel oil"),
    ("दाल", "dal lentils"),
    ("चीनी", "chini sugar"),
    ("पनीर", "paneer"),
    ("दूध", "milk"),
    ("दिन", "days"),
    ("हफ्ते", "weeks"),
    ("बोरा", "bags"),
    ("बोरी", "bags"),
    ("पैकेट", "packets"),
    ("किलो", "kg"),
    ("लीटर", "litres"),
    ("पत्ते", "strips"),
    ("प्लेट", "plates"),
    ("नहीं आ रहा", "not arriving stopped"),
    ("नहीं आ रहे", "not arriving stopped"),
    ("नहीं आया", "not arrived late"),
    ("आज", "today"),
    ("कल", "tomorrow"),
]

HINGLISH_MARKERS = {
    "mere", "meri", "mera", "hamare", "hamari", "dukaan", "dukan", "khatam", "khatm",
    "nahi", "nhi", "aaj", "kal", "parso", "din", "me", "mein", "pe", "par", "ki", "ka", "ke", "se",
    "ko", "hai", "hain", "ho", "gayi", "gaya", "gayaa", "band", "bandh", "aag", "aa",
    "rahe", "rahi", "raha", "aaya", "aayi", "kar", "di", "diya", "lag", "chahiye",
    "kitna", "kitne", "kitni", "batao", "bataiye", "bechte", "bechta", "bikta", "bikte",
    "jyada", "zyada", "kam", "paisa", "paise", "udhar", "bhejo", "jaldi", "maal", "saman",
    "saaman", "dawai", "dawa", "atta", "aata", "ata", "paneer", "chawal", "mandi", "fasal",
    "barish", "hadtal", "hartal", "mehnga", "mehenga", "jayega", "jayegi", "rakha", "bacha",
    "bache", "roz", "pratidin", "tarike", "tareeke", "hisab", "kya", "kaise", "kyu", "kyun",
}

STOPWORDS = {
    "a", "an", "and", "are", "at", "be", "by", "can", "cutoff", "cut", "day", "days",
    "delay", "delayed", "due", "factory", "for", "from", "had", "has", "have", "his",
    "how", "in", "into", "is", "it", "many", "move", "my", "need", "needs", "no", "not",
    "of", "on", "or", "order", "orders", "our", "out", "plant", "production", "qty",
    "quantity", "ship", "stopped", "stop", "strike", "fire", "flood", "down", "closed",
    "closure", "shut", "shutdown", "supplier", "suppliers", "the", "their", "them",
    "there", "this", "to", "transfer", "units", "we", "what", "when", "which", "with",
    "issue", "problem", "about", "because", "if", "off", "up", "got", "going", "now",
    "please", "help", "tell", "give", "show", "explain", "best", "option", "options",
    # Hinglish function/event words (do NOT put item words like atta, aata, paneer, dolo, chips here!)
    "mere", "meri", "mera", "hamare", "hamari", "ki", "ka", "ke", "me", "mein", "pe", "par", "se", "ko",
    "hai", "hain", "ho", "gaya", "gayi", "gayaa", "jayega", "jayegi", "kar", "di", "diya",
    "nahi", "nhi", "aa", "rahe", "rahi", "raha", "aaya", "aayi", "lag", "aag", "band", "bandh",
    "khatam", "khatm", "din", "roz", "aaj", "kal", "parso", "store", "shop", "dukaan", "dukan",
    "medical", "restaurant", "kirana", "bakery", "stock", "delivery", "supply", "running",
    "bhi", "toh", "ye", "yeh", "wo", "woh", "kya", "kaise", "kab", "kyu", "kyun",
    "kitna", "kitne", "kitni", "batao", "bataiye", "bhai", "ji", "abhi", "sirf", "bas",
    "wala", "wali", "wale", "liye", "baad", "pehle", "chahiye", "milega", "karein", "karo",
}

UNIT_WORDS = {
    "unit", "units", "pcs", "piece", "pieces", "pc", "kg", "kilo", "g", "gm", "grams",
    "litre", "litres", "liter", "liters", "l", "ml", "packet", "packets", "pkt", "pkts",
    "bag", "bags", "bori", "bora", "carton", "cartons", "box", "boxes", "peti",
    "plate", "plates", "strip", "strips", "patta", "bottle", "bottles", "lot", "lots",
    "ton", "tons", "tonne", "tonnes", "quintal", "quintals",
}

# Weighted synonyms & category mappings across all business domains
CATEGORY_SYNONYMS: dict[str, list[tuple[str, float]]] = {
    # Manufacturing / electronics / pumps
    "chip": [("controller", 1.0), ("microcontroller", 1.0), ("mc-", 0.98), ("ctrl", 0.98), ("semiconductor", 1.0), ("ic", 0.95), ("pcb", 0.92), ("drive", 0.82), ("electronic", 0.85), ("capacitor", 0.65)],
    "chips": [("controller", 1.0), ("microcontroller", 1.0), ("mc-", 0.98), ("ctrl", 0.98), ("semiconductor", 1.0), ("ic", 0.95), ("pcb", 0.92), ("drive", 0.82), ("electronic", 0.85), ("capacitor", 0.65)],
    "semiconductor": [("controller", 1.0), ("mc-", 0.98), ("ctrl", 0.98), ("ic", 0.95), ("capacitor", 0.72)],
    "semiconductors": [("controller", 1.0), ("mc-", 0.98), ("ctrl", 0.98), ("ic", 0.95), ("capacitor", 0.72)],
    "ic": [("controller", 0.96), ("ctrl", 0.96), ("mc-", 0.95), ("electronic", 0.85)],
    "pcb": [("controller", 0.95), ("drive", 0.88), ("ctrl", 0.95), ("electronic", 0.85)],
    "microcontroller": [("controller", 1.0), ("ctrl", 1.0), ("mc-", 1.0)],
    "controller": [("controller", 1.0), ("ctrl", 1.0), ("mc-", 0.95), ("drive", 0.75)],
    "controllers": [("controller", 1.0), ("ctrl", 1.0), ("mc-", 0.95), ("drive", 0.75)],
    "electronic": [("controller", 0.95), ("capacitor", 0.9), ("drive", 0.85)],
    "electronics": [("controller", 0.95), ("capacitor", 0.9), ("drive", 0.85)],
    "capacitor": [("capacitor", 1.0), ("cap", 0.95)],
    "capacitors": [("capacitor", 1.0), ("cap", 0.95)],
    "motor": [("motor", 0.92), ("controller", 0.88), ("drive", 0.85), ("pump", 0.78)],
    "pump": [("pump", 1.0), ("impeller", 0.7), ("casing", 0.7)],
    "pumps": [("pump", 1.0), ("impeller", 0.7), ("casing", 0.7)],
    "impeller": [("impeller", 1.0), ("imp", 0.9)],
    "impellers": [("impeller", 1.0), ("imp", 0.9)],
    "seal": [("seal", 1.0), ("viton", 0.95), ("gasket", 0.78)],
    "seals": [("seal", 1.0), ("viton", 0.95), ("gasket", 0.78)],
    "gasket": [("gasket", 1.0), ("epdm", 0.95), ("seal", 0.75)],
    "valve": [("valve", 1.0), ("body", 0.75)],
    "valves": [("valve", 1.0), ("body", 0.75)],
    "casting": [("casing", 0.95), ("cast-iron", 0.95), ("foundry", 0.92), ("impeller", 0.8)],
    "castings": [("casing", 0.95), ("cast-iron", 0.95), ("foundry", 0.92), ("impeller", 0.8)],
    "bolt": [("bolt", 1.0), ("fastener", 0.95), ("screw", 0.85), ("nut", 0.8)],
    "bolts": [("bolt", 1.0), ("fastener", 0.95), ("screw", 0.85), ("nut", 0.8)],
    "fastener": [("bolt", 0.95), ("fastener", 1.0), ("screw", 0.9)],
    # Retail / Kirana / Grocery / Apparel
    "atta": [("atta", 1.0), ("wheat flour", 0.98), ("flour", 0.92), ("aashirvaad", 0.9), ("pillsbury", 0.88), ("chakki", 0.88)],
    "aata": [("atta", 1.0), ("wheat flour", 0.98), ("flour", 0.92), ("aashirvaad", 0.9), ("pillsbury", 0.88), ("chakki", 0.88)],
    "ata": [("atta", 1.0), ("wheat flour", 0.98), ("flour", 0.92)],
    "aatta": [("atta", 1.0), ("wheat flour", 0.98), ("flour", 0.92)],
    "flour": [("atta", 0.98), ("flour", 1.0), ("maida", 0.85), ("wheat", 0.85)],
    "chawal": [("rice", 1.0), ("chawal", 1.0), ("basmati", 0.9)],
    "chaval": [("rice", 1.0), ("chawal", 1.0), ("basmati", 0.9)],
    "rice": [("rice", 1.0), ("chawal", 1.0), ("basmati", 0.9)],
    "tel": [("oil", 1.0), ("tel", 1.0), ("mustard", 0.8), ("sunflower", 0.8)],
    "oil": [("oil", 1.0), ("tel", 1.0), ("fortune", 0.8), ("mustard", 0.8)],
    "dal": [("dal", 1.0), ("lentil", 0.95), ("toor", 0.9), ("moong", 0.9)],
    "daal": [("dal", 1.0), ("lentil", 0.95), ("toor", 0.9), ("moong", 0.9)],
    "chini": [("sugar", 1.0), ("chini", 1.0)],
    "sugar": [("sugar", 1.0), ("chini", 1.0)],
    "kapde": [("garment", 1.0), ("apparel", 0.95), ("cloth", 0.95)],
    "kapda": [("garment", 1.0), ("apparel", 0.95), ("cloth", 0.95)],
    "clothes": [("garment", 1.0), ("apparel", 0.95), ("cloth", 0.95)],
    # Pharmacy / Medical Store
    "dawai": [("medicine", 1.0), ("tablet", 0.95), ("paracetamol", 0.9), ("dolo", 0.9), ("syrup", 0.85), ("capsule", 0.85)],
    "dawa": [("medicine", 1.0), ("tablet", 0.95), ("paracetamol", 0.9), ("dolo", 0.9)],
    "medicine": [("medicine", 1.0), ("tablet", 0.95), ("paracetamol", 0.9), ("dolo", 0.9)],
    "dolo": [("dolo", 1.0), ("paracetamol", 0.95), ("calpol", 0.85), ("crocin", 0.85), ("p-650", 0.85)],
    "paracetamol": [("paracetamol", 1.0), ("dolo", 0.95), ("calpol", 0.92), ("crocin", 0.92)],
    # Restaurant / Bakery / Food
    "paneer": [("paneer", 1.0), ("cottage cheese", 0.95), ("malai", 0.8), ("dairy", 0.78)],
    "doodh": [("milk", 1.0), ("doodh", 1.0), ("dairy", 0.85)],
    "dudh": [("milk", 1.0), ("doodh", 1.0), ("dairy", 0.85)],
    "milk": [("milk", 1.0), ("doodh", 1.0), ("dairy", 0.85)],
    "butter": [("butter", 1.0), ("makhan", 0.95), ("amul", 0.8)],
    "maida": [("maida", 1.0), ("refined flour", 0.95), ("flour", 0.9)],
    "bread": [("bread", 1.0), ("loaf", 0.9), ("bakery", 0.85)],
    "cake": [("cake", 1.0), ("bakery", 0.9)],
    # Agriculture
    "beej": [("seed", 1.0), ("seeds", 1.0), ("beej", 1.0)],
    "khad": [("fertilizer", 1.0), ("urea", 0.95), ("dap", 0.92), ("khad", 1.0)],
    "tamatar": [("tomato", 1.0), ("tamatar", 1.0)],
    "pyaz": [("onion", 1.0), ("pyaz", 1.0)],
    "pyaaz": [("onion", 1.0), ("pyaz", 1.0)],
    "aloo": [("potato", 1.0), ("aloo", 1.0)],
    "alu": [("potato", 1.0), ("aloo", 1.0)],
}

KNOWN_CITIES = [
    "indore", "pune", "mumbai", "delhi", "bengaluru", "bangalore", "chennai",
    "hyderabad", "kolkata", "ahmedabad", "surat", "jaipur", "lucknow", "nagpur",
    "bhopal", "nashik", "coimbatore", "vadodara", "rajkot", "ludhiana", "kanpur",
    "patna", "chandigarh", "kochi", "shenzhen", "belagavi", "noida", "gurgaon", "gurugram",
]


def detect_language(text: str) -> str:
    """Detect whether text is Devanagari Hindi ('hi'), Hinglish ('hinglish'), or English ('en')."""
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = re.findall(r"[a-zA-Z]+", text.lower())
    hits = sum(1 for w in words if w in HINGLISH_MARKERS)
    if hits >= 2 or (hits == 1 and any(w in ("khatam", "dukaan", "dukan", "nahi", "nhi", "gayi", "gaya", "aag", "dawai", "atta", "din") for w in words)):
        return "hinglish"
    return "en"


def normalize_problem_text(text: str) -> str:
    """Normalize Devanagari Hindi + Hinglish phrases to searchable English tokens while preserving numbers/SKUs/names."""
    out = text
    for hi_phrase, en_repl in DEVANAGARI_MAP:
        if hi_phrase in out:
            out = out.replace(hi_phrase, f" {en_repl} ")
    return re.sub(r"\s+", " ", out).strip()


def format_business_summary_line(profile: dict[str, Any]) -> str:
    """Build single editable line like 'Kirana shop in Indore · fast-moving groceries · small scale'."""
    btype = profile.get("businessType") or "unknown"
    display_map = {
        "retail shop": "Retail / Kirana shop",
        "wholesaler/distributor": "Wholesaler / Distributor",
        "manufacturer": "Manufacturer",
        "restaurant/food": "Restaurant / Food business",
        "pharmacy": "Pharmacy / Medical store",
        "agriculture": "Agriculture / Produce seller",
        "e-commerce": "E-commerce seller",
        "service": "Service business",
        "unknown": "General supply business",
    }
    label = display_map.get(btype, str(btype).title())
    sector = str(profile.get("sector") or "").lower()
    if btype == "retail shop" and ("kirana" in sector or "grocery" in sector or "groceries" in sector):
        label = "Kirana shop"
    elif btype == "retail shop" and ("garment" in sector or "cloth" in sector or "apparel" in sector):
        label = "Clothing shop"
    elif btype == "restaurant/food" and "bakery" in sector:
        label = "Bakery / Food business"
    elif btype == "manufacturer" and "pump" in sector:
        label = "Pump manufacturer"

    city = (profile.get("city_region") or "").strip()
    head = f"{label} in {city}" if city else label
    scale = profile.get("scale") or "small"
    sec_part = (profile.get("sector") or "general supply").strip()
    return f"{head} · {sec_part} · {scale} scale"


def infer_business_profile(
    text: str,
    *,
    saved_profile: Optional[dict[str, Any]] = None,
    workspace_items: Optional[list[dict[str, Any]]] = None,
    ai_profile: Optional[dict[str, Any]] = None,
) -> tuple[dict[str, Any], bool]:
    """
    Infer business profile from text, AI extraction, and workspace context.
    Returns (validated_profile_dict, explicitly_detected_from_text).
    If text clearly signals a business type (e.g. kirana, medical store, restaurant),
    it overrides/creates rather than misapplying an unrelated saved profile.
    """
    norm = normalize_problem_text(text).lower()
    city: Optional[str] = None
    for c in KNOWN_CITIES:
        if re.search(rf"\b{re.escape(c)}\b", norm):
            city = "Gurugram" if c == "gurugram" else c.title()
            break

    explicit_type: Optional[str] = None
    sector = "general supply"
    scale = "small"
    typical_items: list[str] = []
    perishable = False
    seasonal = False
    regulated = False
    made_from_components = False

    if any(k in norm for k in ("medical store", "pharmacy", "chemist", "pharma retail", "dawai", "dawa", "dolo", "paracetamol", "tablet", "capsule", "syrup")):
        explicit_type = "pharmacy"
        sector = "retail medicines & healthcare"
        regulated = True
        perishable = True
        typical_items = ["medicines", "tablets", "syrups"]
    elif any(k in norm for k in ("restaurant", "cafe", "dhaba", "hotel", "kitchen", "bakery", "catering", "paneer", "biryani", "bread", "cake", "dish", "menu", "plates")):
        explicit_type = "restaurant/food"
        sector = "bakery & fresh food" if "bakery" in norm or "cake" in norm or "bread" in norm else "restaurant & kitchen dishes"
        perishable = True
        typical_items = ["dairy & paneer", "fresh ingredients", "spices"]
    elif any(k in norm for k in ("kirana", "grocery", "groceries", "atta", "aata", "aatta", "chawal", "chaval", "dal", "daal", "chini", "provision", "general store", "clothing shop", "garment shop", "retail shop", "dukaan", "dukan", "shop", "mart", "kapde", "kapda")):
        explicit_type = "retail shop"
        if any(k in norm for k in ("cloth", "garment", "saree", "apparel", "shirt", "kapde", "kapda")):
            sector = "apparel & retail garments"
            seasonal = True
            typical_items = ["apparel", "garments"]
        else:
            sector = "fast-moving groceries"
            seasonal = True
            typical_items = ["atta", "rice", "oil", "daily staples"]
    elif any(k in norm for k in ("wholesaler", "distributor", "stockist", "godown", "dealers", "retailers", "agency", "c&f")):
        explicit_type = "wholesaler/distributor"
        sector = "wholesale distribution"
        scale = "medium"
        typical_items = ["bulk cartons", "trade stock"]
    elif any(k in norm for k in ("farmer", "kisan", "mandi", "harvest", "fasal", "crop", "produce", "beej", "khad", "cold storage", "sabzi")):
        explicit_type = "agriculture"
        sector = "farm produce & agri supply"
        perishable = True
        seasonal = True
        typical_items = ["fresh produce", "seeds", "fertilizer"]
    elif any(k in norm for k in ("amazon", "flipkart", "meesho", "shopify", "d2c", "ecommerce", "e-commerce", "online store", "marketplace", "courier", "listing")):
        explicit_type = "e-commerce"
        sector = "online retail & marketplace"
        scale = "medium"
        typical_items = ["packed SKUs", "courier parcels"]
    elif any(k in norm for k in ("assembly", "bom", "factory", "plant", "manufacturer", "manufacturing", "pump", "pcb", "microcontroller", "semiconductor", "chips", "electronics assembler", "garment factory")):
        explicit_type = "manufacturer"
        sector = "components & assembly manufacturing"
        scale = "medium"
        made_from_components = True
        typical_items = ["components", "subassemblies", "finished units"]

    # Merge AI-extracted profile if deterministic didn't find explicit or to enrich sector/city/items
    if ai_profile and ai_profile.get("businessType") and ai_profile["businessType"] != "unknown":
        if not explicit_type:
            explicit_type = ai_profile["businessType"]
            sector = ai_profile.get("sector") or sector
            scale = ai_profile.get("scale") or scale
            perishable = bool(ai_profile.get("perishable"))
            seasonal = bool(ai_profile.get("seasonal"))
            regulated = bool(ai_profile.get("regulated"))
            made_from_components = bool(ai_profile.get("made_from_components"))
            typical_items = ai_profile.get("typical_items") or typical_items
        if not city and ai_profile.get("city_region"):
            city = ai_profile["city_region"]

    # If saved workspace profile exists and text didn't explicitly name a different business type, reuse saved profile!
    if saved_profile and saved_profile.get("businessType") not in (None, "", "unknown"):
        if not explicit_type or explicit_type == saved_profile.get("businessType"):
            merged = dict(saved_profile)
            if city and not merged.get("city_region"):
                merged["city_region"] = city
            merged["summary_line"] = merged.get("summary_line") or format_business_summary_line(merged)
            validated = BusinessProfileSchema(**merged).model_dump()
            return validated, bool(explicit_type)

    # Infer from existing workspace items if still unknown
    if not explicit_type and workspace_items:
        has_bom_or_comp = any(it.get("item_type") in ("component", "subassembly") for it in workspace_items)
        if has_bom_or_comp:
            explicit_type = "manufacturer"
            sector = "components & finished goods"
            scale = "medium"
            made_from_components = True

    btype = explicit_type or "unknown"
    prof = BusinessProfileSchema(
        name=f"{btype.title()} Profile" if btype != "unknown" else "Workspace Business",
        businessType=btype,  # type: ignore[arg-type]
        sector=sector,
        scale=scale,  # type: ignore[arg-type]
        city_region=city,
        typical_items=typical_items,
        perishable=perishable,
        seasonal=seasonal,
        regulated=regulated,
        made_from_components=made_from_components,
    ).model_dump()
    prof["summary_line"] = format_business_summary_line(prof)
    return prof, bool(explicit_type)


def _resolve_deadline(text: str, tz_name: str = "Asia/Kolkata") -> tuple[Optional[str], Optional[str]]:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    today = datetime.now(tz).date()
    low = normalize_problem_text(text).lower()

    m_iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if m_iso:
        return m_iso.group(1), m_iso.group(1)

    m_dm = re.search(r"\b(\d{1,2})\s+([a-zA-Z]{3,9})\b", text)
    if m_dm and m_dm.group(2).lower() in MONTHS:
        day_n = int(m_dm.group(1))
        mon_n = MONTHS[m_dm.group(2).lower()]
        yr = today.year if (mon_n, day_n) >= (today.month, today.day) else today.year + 1
        try:
            d = date(yr, mon_n, day_n)
            return d.isoformat(), m_dm.group(0)
        except ValueError:
            pass

    if "today" in low or "aaj" in low:
        return today.isoformat(), "today"
    if "tomorrow" in low or "kal" in low:
        d = today + timedelta(days=1)
        return d.isoformat(), "tomorrow"

    for w_name, w_idx in WEEKDAYS.items():
        if re.search(rf"\b{w_name}\b", low):
            delta = (w_idx - today.weekday()) % 7
            if delta == 0 and "next" in low:
                delta = 7
            d = today + timedelta(days=delta)
            return d.isoformat(), f"{w_name.capitalize()} ({d.isoformat()})"

    return None, None


def parse_inline_numbers(raw_text: str) -> dict[str, Any]:
    """
    Parse inline user input like '15 bags, 6 per day', '20 packets 4/day', or '15, 6'.
    Returns dict with optional on_hand_qty, daily_usage, unit.
    """
    txt = normalize_problem_text(raw_text).lower().strip()
    out: dict[str, Any] = {}

    # Pattern 1: "<num> <unit> ... <num> per day / daily / roz / /day"
    m_rate = re.search(r"(\d+(?:\.\d+)?)\s*(?:per\s*day|/day|daily|a\s*day|roz|din\s*me|per\s*din)\b", txt)
    if m_rate:
        out["daily_usage"] = float(m_rate.group(1))

    # Extract all numeric tokens with optional adjacent unit
    nums = list(re.finditer(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?", txt))
    for i, m in enumerate(nums):
        val = float(m.group(1))
        u = (m.group(2) or "").lower()
        if u in UNIT_WORDS and "unit" not in out:
            out["unit"] = u
        # If this match is the daily rate match, don't treat as on_hand
        if m_rate and m.start() >= m_rate.start() and m.start() < m_rate.end():
            continue
        if "on_hand_qty" not in out:
            out["on_hand_qty"] = val
        elif "daily_usage" not in out:
            out["daily_usage"] = val

    return out


def fuzzy_token_score(token: str, target_text: str) -> float:
    """Typo-tolerant fuzzy similarity between a query word and target record text."""
    t_low = token.lower().strip()
    tgt_low = target_text.lower()
    if len(t_low) < 2:
        return 0.0
    if re.search(rf"\b{re.escape(t_low)}\b", tgt_low):
        return 1.0
    if t_low in tgt_low and len(t_low) >= 4:
        return 0.92
    words = re.findall(r"[a-z0-9]+", tgt_low)
    best = 0.0
    t_cons = re.sub(r"[aeiou]", "", t_low)
    for w in words:
        if len(w) < 3:
            continue
        r = SequenceMatcher(None, t_low, w).ratio()
        if len(t_low) >= 4 and len(w) >= 4 and t_low[:3] == w[:3]:
            r = min(1.0, r + 0.06)
        # Consonant skeleton boost for vowel/omission typos like "Shenzen" vs "Shenzhen", "Microtk" vs "Microtek"
        w_cons = re.sub(r"[aeiou]", "", w)
        if len(t_cons) >= 4 and len(w_cons) >= 4:
            cr = SequenceMatcher(None, t_cons, w_cons).ratio()
            if cr >= 0.85:
                r = max(r, cr * 0.92)
        if r > best:
            best = r
    return best


def _classify_problem(
    norm_low: str,
    explicit_orders: list[str],
    qty: Optional[float],
    days_left_hint: Optional[float],
) -> tuple[str, str, Optional[str], Optional[str]]:
    """
    Return (internal_problem_type, part2_problemType_label, event, severity).
    """
    event: Optional[str] = None
    severity: Optional[str] = None

    if "fire" in norm_low or "burn" in norm_low or "aag" in norm_low:
        event = "fire"
        severity = "full_stop"
    elif any(w in norm_low for w in ("flood", "monsoon", "storm", "cyclone", "baadh", "barish")):
        event = "flood"
        severity = "partial" if "partial" in norm_low else "full_stop"
    elif "port" in norm_low and any(w in norm_low for w in ("close", "closure", "block", "congestion", "band")):
        event = "port_closure"
        severity = "full_stop"
    elif any(w in norm_low for w in ("strike", "walkout", "hadtal", "hartal", "chakka jam")):
        event = "transport_strike" if any(w in norm_low for w in ("transport", "truck", "freight", "gaadi", "chakka")) else "labour_strike"
        severity = "full_stop"
    elif any(w in norm_low for w in ("stopped", "stop production", "shut down", "shutdown", "closed", "closure", "halted", "outage", "is down", "offline", "band kar di", "band ho gaya", "bandh", "nahi aa rahe", "nahi aa raha", "not arriving")):
        event = "shutdown"
        severity = "full_stop"
    elif any(w in norm_low for w in ("price", "tariff", "cost spike", "expensive", "mehnga", "mehenga", "rate badh", "daam")):
        event = "price_spike"
        severity = "partial"
    elif any(w in norm_low for w in ("defect", "reject", "quality", "scrap", "recall", "expir", "kharab", "sada", "nakli")):
        event = "quality_defect"
        severity = "partial"
    elif any(w in norm_low for w in ("surge", "spike", "rush", "festival", "diwali", "holi", "eid", "tyohar", "bheed")):
        event = "demand_surge"
        severity = "partial"

    if any(w in norm_low for w in ("partial", "half capacity", "50%", "reduced capacity", "aadha")):
        severity = "partial"

    # Cash shortage check
    if any(w in norm_low for w in ("cash shortage", "no cash", "paisa nahi", "paise nahi", "paise ki kami", "cash kam", "credit limit", "working capital")):
        return "stock_coverage", "cash shortage for purchasing", event, severity or "high"

    if explicit_orders or "can we ship" in norm_low or re.search(r"\border\s+#?\d+", norm_low):
        return "order_check", "order deadline question", event, severity

    if event in ("fire", "shutdown", "labour_strike", "flood") or ("supplier" in norm_low and event is not None) or "is down" in norm_low or "stopped" in norm_low:
        return "supplier_disruption", "supplier stopped", event or "shutdown", severity or "full_stop"

    if event in ("port_closure", "transport_strike"):
        return "transport_port", "transport/port issue", event, severity or "full_stop"

    if event == "price_spike":
        return "price_spike", "price increase", event, severity

    if event == "quality_defect":
        return "quality_issue", "quality/expiry", event, severity

    if event == "demand_surge":
        return "demand_spike", "demand spike/festival rush", event, severity

    if any(w in norm_low for w in ("late", "delayed", "delay", "overdue", "behind schedule", "missed eta", "nahi aaya", "nahi aayi", "not arrived", "deri")):
        # If supplier didn't show up today in restaurant/shop, treat as supplier_disruption/late_delivery
        return "late_delivery", "late delivery", "late_delivery", severity or "partial"

    if any(w in norm_low for w in ("khatam", "running out", "out of stock", "stock out", "low stock", "bache hain")) or days_left_hint is not None:
        return "stock_coverage", "stock running out", event, severity or "high"

    if qty is not None or any(w in norm_low for w in ("transfer", "cutoff", "stock", "inventory", "how many", "coverage")):
        return "stock_coverage", "order deadline question" if "cutoff" in norm_low else "stock running out", event, severity

    if "supplier" in norm_low:
        return "supplier_disruption", "supplier stopped", event or "shutdown", severity or "full_stop"

    return "stock_coverage", "stock running out", event, severity


def extract_problem_deterministic(
    text: str,
    tz_name: str = "Asia/Kolkata",
    saved_profile: Optional[dict[str, Any]] = None,
    workspace_items: Optional[list[dict[str, Any]]] = None,
    ai_parsed: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Deterministic multilingual problem + business profile extractor.
    Merges validated Gemini JSON when available; never invents unknown fields.
    """
    lang = (ai_parsed or {}).get("language") or detect_language(text)
    norm = normalize_problem_text(text)
    low = norm.lower()

    sku_matches = re.findall(r"\b[A-Z]{2,}[A-Z0-9\-]{2,}\b", text)
    ord_prefixed = re.findall(r"\bORD-\d+\b", text.upper())
    ord_after_word = [m.upper() for m in re.findall(r"\border\s+#?([A-Za-z0-9\-]+)\b", text, flags=re.IGNORECASE)]
    order_matches = list(dict.fromkeys(ord_prefixed + ord_after_word))

    # Extract days_until_stockout_hint e.g. "2 din me khatam", "in 2 days", "2 days left"
    days_left_hint: Optional[float] = None
    m_din = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:din|days?|hafte|weeks?)\s*(?:me|mein|in|left|tak)?\s*(?:khatam|khatm|out|run|short|bache)?", low)
    if re.search(r"\b(\d+(?:\.\d+)?)\s*(?:din|days?)\s*(?:me|mein|left|to\s*go|tak)\b", low) or re.search(r"\b(?:in|within)\s*(\d+(?:\.\d+)?)\s*days?\b", low):
        m_hl = re.search(r"(?:(\d+(?:\.\d+)?)\s*(?:din|days?)\s*(?:me|mein|left|to\s*go|tak)|(?:in|within)\s*(\d+(?:\.\d+)?)\s*days?)", low)
        if m_hl:
            days_left_hint = float(m_hl.group(1) or m_hl.group(2))

    # Extract explicit requested quantity (NEVER mistake percentages, dates, order IDs, '2 din', or 'Dolo 650' / '10 kg' pack sizes!)
    qty: Optional[float] = None
    unit = "units"
    ord_tokens = {o.lower() for o in order_matches}
    pct_match = re.search(r"(\d+(?:\.\d+)?)\s*%", low)
    dur_match = re.search(r"\b(\d+)\s*(?:day|days|week|weeks|din|hafte)\b", low)

    # Identify numbers preceded by medicine/product name like "Dolo 650", "Crocin 500", "P 650"
    dosage_nums = {
        m.group(1)
        for m in re.finditer(r"\b(?:dolo|crocin|calpol|azithral|augmentin|paracetamol|pantop|metformin|ecosprin|vicks|amox|combiflam|pcm)\s*[- ]?\s*(\d+)\b", low)
    }

    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*([a-zA-Z%]+)?\b", low):
        num_str = m.group(1)
        if num_str in ord_tokens or f"ord-{num_str}" in ord_tokens or num_str in dosage_nums:
            continue
        nxt = (m.group(2) or "").lower()
        if nxt in MONTHS or nxt in ("%", "percent", "day", "days", "week", "weeks", "din", "hafte", "mg", "ml", "v", "mm"):
            continue
        # Skip pack sizes like "10 kg" right after an item word like "atta 10 kg" unless followed by bags/packets
        before_slice = low[max(0, m.start() - 18) : m.start()]
        if nxt in ("kg", "g", "gm", "ml", "l") and any(w in before_slice for w in ("atta", "aata", "rice", "chawal", "sugar", "chini", "dal", "oil", "tel", "paneer")):
            continue
        qty = float(num_str)
        if nxt in UNIT_WORDS:
            unit = nxt
        break

    # If text contains both current stock & daily usage (e.g. "15 bags, 6 per day" or "20 bags hain aur roz 5 bikte"), capture them!
    inline_on_hand: Optional[float] = None
    inline_daily: Optional[float] = None
    if any(k in low for k in ("per day", "/day", "daily", "roz", "pratidin", "har din", "a day")):
        inl = parse_inline_numbers(text)
        if inl.get("on_hand_qty") is not None and inl.get("daily_usage") is not None:
            inline_on_hand = inl["on_hand_qty"]
            inline_daily = inl["daily_usage"]
            if inl.get("unit") and unit == "units":
                unit = inl["unit"]
            qty = None  # Don't confuse on_hand with requested_qty when user gave stock + daily rate!

    # Detect explicit units even when qty wasn't stated
    if unit == "units":
        for uw in ("packets", "packet", "bags", "bag", "cartons", "carton", "strips", "strip", "plates", "plate", "kg", "litres", "litre", "pieces", "piece"):
            if re.search(rf"\b{uw}\b", low):
                unit = uw if uw.endswith("s") or uw == "kg" else f"{uw}s"
                break

    problem_type, ptype_label, event, severity = _classify_problem(low, order_matches, qty, days_left_hint)

    if "transfer" in low or "move" in low:
        decision_type = "transfer"
    elif "expedite" in low or "air" in low or "backup" in low or "source" in low or problem_type == "supplier_disruption":
        decision_type = "source_or_expedite"
    else:
        decision_type = "coverage_and_action"

    raw_words = re.findall(r"[a-zA-Z0-9\-]{2,}", low)
    item_words: list[str] = []
    query_tokens: list[str] = []
    for w in raw_words:
        if w in STOPWORDS or w in WEEKDAYS or w in MONTHS or w.isdigit() or w in KNOWN_CITIES:
            continue
        if w in CATEGORY_SYNONYMS:
            item_words.append(w)
        query_tokens.append(w)

    # Also capture explicit multi-word product mentions like "Dolo 650"
    named_items: list[str] = []
    for m_med in re.finditer(r"\b(dolo\s*650|crocin\s*\d+|calpol\s*\d+|paracetamol\s*\d*)\b", text, flags=re.IGNORECASE):
        named_items.append(m_med.group(1).strip())
        item_words.append("dolo")

    # Supplier hint heuristic (capitalized proper names or token before "band ho gaya" / "stopped" / "is down")
    cap_phrases = re.findall(r"\b([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,})*)\b", text)
    cap_filtered = [
        p for p in cap_phrases
        if p.lower() not in STOPWORDS and p.lower() not in WEEKDAYS and p.lower() not in MONTHS
        and p.lower() not in ("dolo", "restaurant", "kirana", "medical", "can", "we", "how")
    ]
    supplier_hint = cap_filtered[0] if cap_filtered else None

    deadline_date, deadline_label = _resolve_deadline(text, tz_name)
    stated_duration = int(dur_match.group(1)) * (7 if ("week" in dur_match.group(0) or "hafte" in dur_match.group(0)) else 1) if (dur_match and days_left_hint is None) else None
    stated_cap = float(pct_match.group(1)) if pct_match else (50.0 if severity == "partial" else (0.0 if severity == "full_stop" else None))

    # Merge AI JSON if available (strictly guarded)
    candidate_proposals: list[dict[str, str]] = []
    on_hand_qty: Optional[float] = inline_on_hand
    daily_usage: Optional[float] = inline_daily
    location: Optional[str] = None
    if ai_parsed:
        if ai_parsed.get("problem_type") and problem_type == "stock_coverage" and not days_left_hint:
            problem_type = ai_parsed["problem_type"]
        if ai_parsed.get("problemType") and ptype_label == "stock running out" and not days_left_hint:
            ptype_label = ai_parsed["problemType"]
        if not event and ai_parsed.get("event"):
            event = ai_parsed["event"]
        if not supplier_hint and ai_parsed.get("supplier_hint"):
            supplier_hint = ai_parsed["supplier_hint"]
        if ai_parsed.get("item_words"):
            item_words = list(dict.fromkeys(item_words + ai_parsed["item_words"]))
        if ai_parsed.get("items"):
            named_items = list(dict.fromkeys(named_items + ai_parsed["items"]))
        if qty is None and ai_parsed.get("requested_qty") is not None and problem_type in ("stock_coverage", "order_check"):
            cand = float(ai_parsed["requested_qty"])
            if str(int(cand)) not in ord_tokens and str(int(cand)) not in dosage_nums:
                qty = cand
        on_hand_qty = ai_parsed.get("on_hand_qty")
        daily_usage = ai_parsed.get("daily_usage")
        if ai_parsed.get("unit") and unit == "units":
            unit = ai_parsed["unit"]
        location = ai_parsed.get("location")
        if not order_matches and ai_parsed.get("explicit_orders"):
            order_matches = ai_parsed["explicit_orders"]
        if not sku_matches and ai_parsed.get("explicit_skus"):
            sku_matches = ai_parsed["explicit_skus"]
        if not stated_duration and ai_parsed.get("duration_days"):
            stated_duration = ai_parsed["duration_days"]
        if not severity and ai_parsed.get("severity"):
            severity = ai_parsed["severity"]
        if not days_left_hint and ai_parsed.get("days_until_stockout_hint"):
            days_left_hint = ai_parsed["days_until_stockout_hint"]
        candidate_proposals = ai_parsed.get("candidate_proposals") or []

    profile_dict, prof_explicit = infer_business_profile(
        text,
        saved_profile=saved_profile,
        workspace_items=workspace_items,
        ai_profile=(ai_parsed or {}).get("business_profile"),
    )
    if not location:
        location = profile_dict.get("city_region")

    # Apply business-type natural default unit if user didn't state one
    if unit == "units":
        bt = profile_dict.get("businessType")
        if bt == "pharmacy":
            unit = "strips"
        elif bt == "restaurant/food":
            unit = "kg" if any(w in low for w in ("paneer", "atta", "maida", "cheese", "butter", "sugar")) else "plates"
        elif bt == "retail shop":
            unit = "bags" if any(w in low for w in ("atta", "aata", "ata", "rice", "chawal")) else "packets"

    items_extracted = list(dict.fromkeys(named_items + item_words + [t for t in query_tokens if t not in (supplier_hint or "").lower().split()]))
    if not items_extracted and sku_matches:
        items_extracted = list(sku_matches)

    constraints = []
    if "cutoff" in low or "deadline" in low or deadline_date:
        constraints.append(f"Arrive before {deadline_label or deadline_date or 'cutoff'}")
    if "unreserved" in low or "usable" in low:
        constraints.append("Use unreserved usable inventory only")
    if severity == "full_stop":
        constraints.append("Supplier supply halted (0% capacity)")
    elif severity == "partial":
        constraints.append(f"Partial supplier capacity ({stated_cap or 50:g}%)")

    # Validate Part 2 extracted JSON schema
    validated_problem = ProblemExtractionSchema(
        language=lang,  # type: ignore[arg-type]
        translated_english=(ai_parsed or {}).get("translated_english") or norm,
        problemType=ptype_label,  # type: ignore[arg-type]
        items=items_extracted[:6],
        supplier=supplier_hint,
        quantities={
            "requested_qty": qty,
            "on_hand_qty": on_hand_qty,
            "daily_usage": daily_usage,
            "unit": unit,
        },
        dates={
            "deadline_date": deadline_date,
            "deadline_label": deadline_label,
            "days_until_stockout_hint": days_left_hint,
            "duration_days": stated_duration,
        },
        location=location,
        severity=severity,  # type: ignore[arg-type]
    ).model_dump()

    return {
        "language": lang,
        "translated_english": validated_problem["translated_english"],
        "problemType": ptype_label,
        "problem_type": problem_type,
        "event": event,
        "severity": severity,
        "supplier_hint": supplier_hint,
        "items_extracted": items_extracted[:6],
        "item_words": sorted(set(item_words)),
        "entity_keywords": sorted(set(item_words + query_tokens)),
        "query_tokens": query_tokens,
        "decision_type": decision_type,
        "requested_qty": qty,
        "on_hand_qty": on_hand_qty,
        "daily_usage": daily_usage,
        "days_until_stockout_hint": days_left_hint,
        "unit": unit,
        "location": location,
        "deadline_date": deadline_date,
        "deadline_label": deadline_label,
        "explicit_skus": sku_matches,
        "explicit_orders": order_matches,
        "stated_duration_days": stated_duration,
        "stated_capacity_pct": stated_cap,
        "candidate_proposals": candidate_proposals,
        "constraints": constraints,
        "timezone": tz_name,
        "parser_mode": "gemini_json" if ai_parsed else "deterministic",
        "business_profile": profile_dict,
        "profile_explicitly_detected": prof_explicit,
        "extracted_problem": validated_problem,
    }
