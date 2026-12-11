from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

# Known salt/composition & menu-dish domain knowledge (used purely as domain playbook guidance, never as fake workspace inventory)
PHARMA_SALT_MAP: dict[str, dict[str, Any]] = {
    "dolo": {
        "salt": "Paracetamol 650 mg",
        "equivalents": ["Calpol 650", "Crocin 650", "P-650", "Pacimol 650"],
        "expiry_note": "Check batch expiry (FEFO — dispense nearest-expiry stock first) and verify 650 mg vs 500 mg strength.",
    },
    "crocin": {
        "salt": "Paracetamol 500 mg / 650 mg (verify exact strength on strip)",
        "equivalents": ["Dolo 500 / 650", "Calpol 500 / 650", "Pacimol"],
        "expiry_note": "Verify exact strength (500 mg vs 650 mg) and batch expiry before dispensing.",
    },
    "calpol": {
        "salt": "Paracetamol 500 mg / 650 mg (verify exact strength)",
        "equivalents": ["Dolo 650", "Crocin 650", "P-650"],
        "expiry_note": "Check batch expiry and confirm strength with pharmacist.",
    },
    "paracetamol": {
        "salt": "Paracetamol (Acetaminophen) — verify mg strength",
        "equivalents": ["Dolo 650", "Calpol 650", "Crocin 650"],
        "expiry_note": "Match exact mg strength and check strip expiry.",
    },
}

RESTAURANT_DISH_MAP: dict[str, dict[str, Any]] = {
    "paneer": {
        "dishes": ["Paneer Butter Masala", "Palak Paneer", "Kadai Paneer", "Paneer Tikka", "Shahi Paneer"],
        "alternates": ["Tofu / Soya Chaap (for veg gravies)", "Mushroom / Mixed Veg specials", "Local dairy / Verka / Amul fresh block"],
        "shelf_life_days": 3,
    },
    "milk": {
        "dishes": ["Tea / Coffee", "Kheer / Desserts", "Malai Kofta", "White Sauce Pasta"],
        "alternates": ["Tetra Pak UHT milk", "Evaporated milk / Khoya for desserts"],
        "shelf_life_days": 2,
    },
    "doodh": {
        "dishes": ["Tea / Coffee", "Desserts / Kheer", "Curd / Lassi"],
        "alternates": ["Tetra Pak UHT milk", "Local dairy booth backup"],
        "shelf_life_days": 2,
    },
    "butter": {
        "dishes": ["Dal Makhani", "Butter Chicken", "Paneer Butter Masala", "Naan / Kulcha"],
        "alternates": ["White butter / Ghee / Neutral oil + cream blend"],
        "shelf_life_days": 14,
    },
    "maida": {
        "dishes": ["Naan / Kulcha / Bhatura", "Samosa / Momos", "Bakery breads & puffs"],
        "alternates": ["Whole wheat atta blend (for tandoori roti)", "Local chakki / wholesale flour bag"],
        "shelf_life_days": 30,
    },
}

RETAIL_SUBSTITUTE_MAP: dict[str, list[str]] = {
    "atta": ["Aashirvaad Shudh Chakki", "Pillsbury Chakki Fresh", "Fortune Chakki Fresh", "Local Chakki 5 kg / 10 kg bags"],
    "rice": ["India Gate / Daawat everyday basmati", "Local kolam / sona masoori loose packs"],
    "chawal": ["India Gate / Daawat everyday basmati", "Local kolam / sona masoori loose packs"],
    "oil": ["Fortune / Saffola / Dhara / local mustard oil 1L pouch"],
    "tel": ["Fortune / Saffola / Dhara / local mustard oil 1L pouch"],
    "sugar": ["Loose / 1 kg branded sugar packs"],
    "chini": ["Loose / 1 kg branded sugar packs"],
}


def _loc_text(lang: str, en: str, hinglish: str, hi: str) -> str:
    if lang == "hi":
        return hi
    if lang == "hinglish":
        return hinglish
    return en


def _format_understood_problem(parsed: dict[str, Any]) -> str:
    lang = parsed.get("language", "en")
    ptype = parsed.get("problemType", "stock running out")
    items = parsed.get("items_extracted") or []
    item_str = ", ".join(items[:2]) if items else ("stock" if lang != "hi" else "स्टॉक")
    sup = parsed.get("supplier_hint")
    days_hint = parsed.get("days_until_stockout_hint")
    dur = parsed.get("stated_duration_days")

    if lang == "hi":
        parts = [f"समस्या: {ptype}"]
        if item_str:
            parts.append(f"आइटम: {item_str}")
        if sup:
            parts.append(f"सप्लायर: {sup}")
        if days_hint:
            parts.append(f"अनुमानित स्टॉक: ~{days_hint:g} दिन")
        elif dur:
            parts.append(f"बाधा अवधि: {dur} दिन")
        return "समझा गया: " + " · ".join(parts)

    if lang == "hinglish":
        parts = [ptype]
        if item_str:
            parts.append(item_str)
        if sup:
            parts.append(f"supplier: {sup}")
        if days_hint:
            parts.append(f"~{days_hint:g} din me khatam")
        elif dur:
            parts.append(f"{dur} din outage")
        return "Understood: " + " · ".join(parts)

    parts = [ptype]
    if item_str:
        parts.append(item_str)
    if sup:
        parts.append(f"supplier: {sup}")
    if days_hint:
        parts.append(f"~{days_hint:g} days remaining")
    elif dur:
        parts.append(f"{dur}d outage")
    return "Understood: " + " · ".join(parts)


def get_playbook_guidance(
    *,
    business_profile: dict[str, Any],
    parsed: dict[str, Any],
) -> dict[str, Any]:
    """Return business-type specific playbook framing, steps, customer message, and missing-number prompts."""
    btype = business_profile.get("businessType") or "unknown"
    lang = parsed.get("language", "en")
    items = parsed.get("items_extracted") or parsed.get("item_words") or ["item"]
    item_name = items[0] if items else "item"
    item_low = item_name.lower()
    if item_low in ("aata", "aatta", "ata"):
        item_low = "atta"
    unit = parsed.get("unit") or "units"
    sup_hint = parsed.get("supplier_hint") or _loc_text(lang, "your current supplier", "aapka current supplier", "आपका वर्तमान सप्लायर")

    if btype == "pharmacy":
        salt_info = next((v for k, v in PHARMA_SALT_MAP.items() if k in item_low), None)
        salt_label = salt_info["salt"] if salt_info else f"exact active salt/composition of {item_name}"
        equivs = ", ".join(salt_info["equivalents"]) if salt_info else f"another brand with the exact same salt & mg strength"
        meaning = _loc_text(
            lang,
            f"For a medical store/pharmacy, running out of {item_name} risks losing chronic/fever prescriptions. Substitution is strictly allowed ONLY with the same salt/composition ({salt_label}), and a licensed pharmacist must confirm before dispensing.",
            f"Medical store ke liye {item_name} khatam hone par customer wapas ja sakta hai. Substitute SIRF same salt/composition ({salt_label}) wali dawai se hi karein, aur dene se pehle licensed pharmacist confirm karein.",
            f"मेडिकल स्टोर के लिए {item_name} खत्म होने पर ग्राहक वापस जा सकते हैं। विकल्प केवल उसी साल्ट/कंपोज़िशन ({salt_label}) की दवा से दें, और देने से पहले लाइसेंस प्राप्त फार्मासिस्ट से पुष्टि ज़रूर कराएं।",
        )
        steps = [
            {"label": _loc_text(lang, f"1. Verify same-salt equivalents ({salt_label})", f"1. Same salt ({salt_label}) ke options check karein", f"1. समान साल्ट ({salt_label}) के विकल्प जांचें"), "status": "immediate", "detail": _loc_text(lang, f"Check shelf stock for {equivs}. A pharmacist must confirm strength & dosage before substituting.", f"Shelf par {equivs} check karein. Pharmacist se strength aur dosage confirm zaroor karwayein.", f"शेल्फ पर {equivs} जांचें। बदलने से पहले फार्मासिस्ट से डोज़ की पुष्टि कराएं।")},
            {"label": _loc_text(lang, "2. Audit shelf & batch expiry (FEFO)", "2. Bache hue strips aur expiry date check karein", "2. बचे हुए स्ट्रिप्स और एक्सपायरी डेट जांचें"), "status": "immediate", "detail": salt_info["expiry_note"] if salt_info else "Verify remaining strips and check earliest expiry dates."},
            {"label": _loc_text(lang, "3. Call local pharma stockist / C&F", "3. Local pharma stockist / distributor ko urgent order dein", "3. स्थानीय फार्मा स्टॉकिस्ट को तुरंत ऑर्डर दें"), "status": "immediate", "detail": _loc_text(lang, f"Order small replenishment lot of {item_name} from backup local stockist for same-day delivery.", f"Backup local pharma distributor se {item_name} ki chhoti lot same-day delivery ke liye mangwayein.", f"बैकअप फार्मा डिस्ट्रीब्यूटर से {item_name} की छोटी खेप आज ही मंगवाएं।")},
            {"label": _loc_text(lang, "4. Log reorder threshold", "4. Reorder point set karein", "4. रीऑर्डर स्तर सेट करें"), "status": "recommended", "detail": _loc_text(lang, "Keep 5–7 days buffer for fast-moving OTC & fever strips.", "Fast-moving dawaiyon ke liye 5–7 din ka buffer rakhein.", "तेजी से बिकने वाली दवाओं के लिए 5–7 दिन का बफर रखें।")},
        ]
        cust_msg = _loc_text(
            lang,
            f"Tell customers: '{item_name} is temporarily out; we have the exact same composition ({salt_label}) approved by our pharmacist, or fresh {item_name} arrives by [time].'",
            f"Customers ko bolein: '{item_name} abhi khatam hai; humare pharmacist ke confirm karne par bilkul same salt ({salt_label}) wala brand available hai, ya naya stock [time] tak aa jayega.'",
            f"ग्राहकों से कहें: '{item_name} अभी खत्म है; फार्मासिस्ट की पुष्टि के बाद बिल्कुल वही साल्ट ({salt_label}) उपलब्ध है, या नया स्टॉक [समय] तक आ जाएगा।'",
        )
        missing_q = _loc_text(
            lang,
            f"How many {unit} of {item_name} are left and how many do you sell per day?",
            f"{item_name} ke kitne {unit} bache hain aur roz kitne bikte hain?",
            f"{item_name} के कितने {unit} बचे हैं और रोज़ कितने बिकते हैं?",
        )
        return {
            "meaning": meaning,
            "steps": steps,
            "customer_message": cust_msg,
            "missing_question": missing_q,
            "pharmacist_note": _loc_text(
                lang,
                f"Pharmacist confirmation required: substitute {item_name} ONLY with identical salt/composition ({salt_label}). Track batch expiry dates.",
                f"Pharmacist confirmation zaroori hai: {item_name} ka substitute SIRF same salt/composition ({salt_label}) se karein aur expiry date track karein.",
                f"फार्मासिस्ट की पुष्टि आवश्यक: {item_name} का विकल्प केवल समान साल्ट/कंपोज़िशन ({salt_label}) से ही दें और एक्सपायरी ट्रैक करें।",
            ),
            "inline_fields": [
                {"key": "on_hand_qty", "label": _loc_text(lang, f"Strips/units left", "Bache hue strips/units", "बचे हुए स्ट्रिप्स"), "unit": unit},
                {"key": "daily_usage", "label": _loc_text(lang, "Sold per day", "Roz kitne bikte hain", "रोज़ की बिक्री"), "unit": f"{unit}/day"},
            ],
        }

    if btype == "restaurant/food":
        dish_info = next((v for k, v in RESTAURANT_DISH_MAP.items() if k in item_low), None)
        dishes = ", ".join(dish_info["dishes"]) if dish_info else f"all menu dishes using {item_name}"
        alts = ", ".join(dish_info["alternates"]) if dish_info else f"alternate ingredient or local wholesale market pickup"
        shelf = dish_info["shelf_life_days"] if dish_info else 3
        meaning = _loc_text(
            lang,
            f"For a restaurant/food kitchen, missing {item_name} (perishable, ~{shelf}-day shelf life) immediately threatens service for: {dishes}. Avoid over-buying due to spoilage risk.",
            f"Restaurant/kitchen me {item_name} na aane se ye dishes ruk sakti hain: {dishes}. Ye perishable hai (~{shelf} din shelf life), isliye wastage se bachne ke liye zaroorat bhar hi khareedein.",
            f"रेस्टोरेंट/रसोई में {item_name} न आने से ये डिश प्रभावित होंगी: {dishes}। यह जल्दी खराब होने वाला सामान है (~{shelf} दिन), इसलिए बर्बादी से बचने के लिए सीमित मात्रा में ही खरीदें।",
        )
        steps = [
            {"label": _loc_text(lang, f"1. Count kitchen stock & allocate to top-margin dishes", "1. Kitchen me bacha stock ginkar high-margin dishes ke liye bachayein", "1. रसोई का बचा स्टॉक गिनकर मुख्य डिश के लिए बचाएं"), "status": "immediate", "detail": _loc_text(lang, f"Prioritize signature dishes among: {dishes}.", f"In dishes ko priority dein: {dishes}.", f"इन डिश को प्राथमिकता दें: {dishes}।")},
            {"label": _loc_text(lang, "2. Pause slow/low-margin dishes on menu & delivery apps", "2. Kam bikne wali dishes menu aur Swiggy/Zomato par pause karein", "2. कम मार्जिन वाली डिश मेन्यू और डिलीवरी ऐप पर रोकें"), "status": "immediate", "detail": _loc_text(lang, "Temporarily mark affected items unavailable to prevent order cancellations.", "Order cancel hone se bachane ke liye affected dishes ko temporarily off karein.", "ऑर्डर कैंसल होने से बचाने के लिए प्रभावित डिश अस्थायी रूप से बंद करें।")},
            {"label": _loc_text(lang, "3. Source local dairy/mandi backup (today's need only)", "3. Aaj ki zaroorat ke liye local dairy ya mandi se backup lein", "3. आज की जरूरत के लिए स्थानीय डेयरी या मंडी से बैकअप लें"), "status": "immediate", "detail": _loc_text(lang, f"Buy only 1–2 days usage (~{shelf}d shelf life) to avoid wastage. Alternates: {alts}.", f"Wastage rokne ke liye sirf 1–2 din ka maal lein. Alternates: {alts}.", f"बर्बादी रोकने के लिए केवल 1-2 दिन का स्टॉक लें। विकल्प: {alts}।")},
            {"label": _loc_text(lang, "4. Check dish-level daily usage & alternate vendor", "4. Har dish me roz ki khapat note karein aur backup vendor jodein", "4. प्रति डिश दैनिक खपत नोट करें"), "status": "recommended", "detail": _loc_text(lang, "Keep 1 local backup dairy/produce vendor for same-morning rescue.", "Subah ki emergency ke liye 1 local backup vendor taiyar rakhein.", "सुबह की इमरजेंसी के लिए 1 स्थानीय बैकअप सप्लायर रखें।")},
        ]
        cust_msg = _loc_text(
            lang,
            f"Tell guests / delivery apps: 'Fresh {item_name} specials are temporarily paused today; recommend our chef specials / alternate dishes.'",
            f"Guests ko bolein: '{item_name} ki kuch dishes aaj temporarily unavailable hain — aaj humari chef special dishes try karein.'",
            f"ग्राहकों से कहें: '{item_name} वाली कुछ डिश आज अस्थायी रूप से उपलब्ध नहीं हैं — कृपया हमारी अन्य स्पेशल डिश ट्राई करें।'",
        )
        missing_q = _loc_text(
            lang,
            f"How many {unit} of {item_name} are in the kitchen and how many {unit} do your dishes use per day?",
            f"Kitchen me kitne {unit} {item_name} bache hain aur roz kitne {unit} lagte hain?",
            f"रसोई में कितने {unit} {item_name} बचे हैं और रोज़ कितने {unit} लगते हैं?",
        )
        return {
            "meaning": meaning,
            "steps": steps,
            "customer_message": cust_msg,
            "missing_question": missing_q,
            "affected_dishes": dish_info["dishes"] if dish_info else [],
            "inline_fields": [
                {"key": "on_hand_qty", "label": _loc_text(lang, "Stock in kitchen", "Kitchen me stock", "रसोई में स्टॉक"), "unit": unit},
                {"key": "daily_usage", "label": _loc_text(lang, "Daily usage across dishes", "Roz ki khapat", "दैनिक खपत"), "unit": f"{unit}/day"},
            ],
        }

    if btype == "retail shop":
        subs = RETAIL_SUBSTITUTE_MAP.get(item_low, [f"trusted alternate brand of {item_name}", f"smaller pack size of {item_name}"])
        subs_str = ", ".join(subs[:3])
        meaning = _loc_text(
            lang,
            f"For a retail/kirana shop, {item_name} is a fast-moving staple bought for resale (no manufacturing BOM). Running out risks losing daily footfall; bridge the gap via local wholesale mandi/cash-and-carry in smaller, frequent lots while offering accepted substitute brands.",
            f"Kirana/retail shop me {item_name} fast-moving item hai jo seedha becha jata hai. Stock khatam hone par roz ke grahak doosri dukaan ja sakte hain. Chhoti lot me local wholesaler se turant maal mangwayein aur accepted substitute brands offer karein.",
            f"किराना/खुदरा दुकान में {item_name} तेजी से बिकने वाला सामान है। स्टॉक खत्म होने पर रोज़ के ग्राहक टूट सकते हैं। स्थानीय थोक व्यापारी से छोटी मात्रा में तुरंत स्टॉक मंगवाएं और स्वीकार्य विकल्प ब्रांड दें।",
        )
        steps = [
            {"label": _loc_text(lang, f"1. Count shop + backroom stock of {item_name}", f"1. Dukaan aur godown me {item_name} ka stock ginein", f"1. दुकान में {item_name} का बचा स्टॉक गिनें"), "status": "immediate", "detail": _loc_text(lang, "Check shelf and backroom bags/packets and compare against daily sales.", "Shelf aur piche rakhe stock ko roz ki bikri se milayein.", "शेल्फ और गोदाम के स्टॉक को रोज़ की बिक्री से मिलाएं।")},
            {"label": _loc_text(lang, "2. Buy a smaller bridge lot from local wholesaler/mandi", "2. Local wholesale mandi se chhoti quantity (3–5 din ka maal) lein", "2. स्थानीय थोक बाजार से 3-5 दिन का छोटा स्टॉक लें"), "status": "immediate", "detail": _loc_text(lang, f"Avoid locking excess cash; buy smaller lots more often until {sup_hint} resumes.", f"Zyada cash block kiye bina chhoti lot me turant maal uthayein jab tak {sup_hint} wapas shuru na ho.", f"अधिक नकदी फंसाए बिना छोटी खेप लें जब तक {sup_hint} दोबारा शुरू न हो।")},
            {"label": _loc_text(lang, "3. Stock accepted substitute brands", "3. Grahakon ko pasand aane wale substitute brands rakhein", "3. ग्राहकों के स्वीकार्य विकल्प ब्रांड रखें"), "status": "immediate", "detail": _loc_text(lang, f"Offer equivalents like: {subs_str}.", f"Ye substitutes rakh sakte hain: {subs_str}.", f"ये विकल्प रख सकते हैं: {subs_str}।")},
            {"label": _loc_text(lang, "4. Watch festival / weekend rush & restock cash", "4. Weekend/tyohar ki maang aur cash budget check karein", "4. त्योहार/वीकेंड की मांग और नकदी बजट जांचें"), "status": "recommended", "detail": _loc_text(lang, "Keep working capital ready for fast-moving items rather than slow movers.", "Slow-moving items ke bajay fast-moving items par cash lagayein.", "धीमे बिकने वाले सामान की बजाय तेज़ बिकने वाले सामान पर नकदी लगाएं।")},
        ]
        cust_msg = _loc_text(
            lang,
            f"Tell customers: 'Fresh {item_name} arrives shortly; today we have {subs[0]} in stock at the same quality/price range.'",
            f"Customers ko bolein: '{item_name} ka naya stock aa raha hai; tab tak aap {subs[0]} le sakte hain, quality bilkul badhiya hai.'",
            f"ग्राहकों से कहें: '{item_name} का नया स्टॉक जल्द आ रहा है; तब तक आप {subs[0]} ले सकते हैं।'",
        )
        missing_q = _loc_text(
            lang,
            f"How many {unit} of {item_name} are left in stock and how many {unit} do you sell per day?",
            f"Aapke paas {item_name} ke kitne {unit} bache hain aur roz kitne {unit} bikte hain?",
            f"आपके पास {item_name} के कितने {unit} बचे हैं और रोज़ कितने {unit} बिकते हैं?",
        )
        return {
            "meaning": meaning,
            "steps": steps,
            "customer_message": cust_msg,
            "missing_question": missing_q,
            "inline_fields": [
                {"key": "on_hand_qty", "label": _loc_text(lang, "Stock left", "Bacha stock", "बचा स्टॉक"), "unit": unit},
                {"key": "daily_usage", "label": _loc_text(lang, "Sold per day", "Roz ki bikri", "रोज़ की बिक्री"), "unit": f"{unit}/day"},
            ],
        }

    if btype == "wholesaler/distributor":
        meaning = _loc_text(
            lang,
            f"For a wholesaler/distributor, disruption on {item_name} hits downstream retailers. Focus on godown-to-godown transfers, allocating remaining stock by retailer priority & margin, alternate brands, and credit-term flexibility.",
            f"Wholesaler/distributor ke liye {item_name} rukne par aapke retailers affect honge. Godown transfer karein, high-margin/priority retailers ko pehle allocate karein, aur alternate brand ya credit terms adjust karein.",
            f"थोक विक्रेता/वितरक के लिए {item_name} रुकने से आपके रिटेलर्स प्रभावित होंगे। गोदामों के बीच ट्रांसफर करें और प्राथमिकता वाले रिटेलर्स को पहले स्टॉक आवंटित करें।",
        )
        steps = [
            {"label": _loc_text(lang, "1. Freeze open bulk allocations & check all godowns", "1. Sabhi godowns ka stock check karke priority allocation karein", "1. सभी गोदामों का स्टॉक जांचें और प्राथमिकता तय करें"), "status": "immediate", "detail": "Reserve remaining cartons/units for Tier-1 regular retailers and highest-margin SKUs."},
            {"label": _loc_text(lang, "2. Transfer stock between branches/godowns", "2. Doosre godown se stock transfer karein", "2. दूसरे गोदाम से स्टॉक ट्रांसफर करें"), "status": "immediate", "detail": "Rebalance excess slow-moving stock from secondary godowns."},
            {"label": _loc_text(lang, "3. Offer alternate brands & adjust credit terms", "3. Alternate brand aur credit/payment cycle offer karein", "3. वैकल्पिक ब्रांड और क्रेडिट शर्तें दें"), "status": "recommended", "detail": "Prevent retailer churn by offering equivalent SKUs on similar credit days."},
        ]
        cust_msg = _loc_text(
            lang,
            f"Tell retailers: 'Supply of {item_name} is constrained; we are dispatching partial lots to keep your shelves running and offering equivalent alternate brands.'",
            f"Retailers ko bolein: '{item_name} ki supply abhi tight hai; hum partial lot aur equivalent alternate brand bhej rahe hain taaki aapki bikri na ruke.'",
            f"रिटेलर्स को कहें: '{item_name} की आपूर्ति अभी सीमित है; आपकी बिक्री न रुके इसलिए हम आंशिक खेप और वैकल्पिक ब्रांड भेज रहे हैं।'",
        )
        missing_q = _loc_text(
            lang,
            f"How many {unit} are in your godown and what is your daily dispatch rate?",
            f"Godown me kitne {unit} bache hain aur roz kitni dispatch hoti hai?",
            f"गोदाम में कितने {unit} हैं और रोज़ कितनी सप्लाई होती है?",
        )
        return {
            "meaning": meaning, "steps": steps, "customer_message": cust_msg, "missing_question": missing_q,
            "inline_fields": [
                {"key": "on_hand_qty", "label": "Godown stock", "unit": unit},
                {"key": "daily_usage", "label": "Daily dispatch", "unit": f"{unit}/day"},
            ],
        }

    if btype == "agriculture":
        meaning = _loc_text(
            lang,
            f"For produce/agriculture, {item_name} depends on harvest timing, weather, cold-storage life, and mandi price swings. Protect quality and lock alternate buyers/mandis quickly.",
            f"Kheti/mandi ke kaam me {item_name} par mausam, harvest time, cold storage aur mandi bhav ka seedha asar padta hai. Quality bachane ke liye alternate mandi ya buyer turant dekhein.",
            f"कृषि/उपज में {item_name} पर मौसम, कटाई, कोल्ड स्टोरेज और मंडी भाव का सीधा असर पड़ता है। गुणवत्ता बचाने के लिए वैकल्पिक मंडी या खरीदार तुरंत देखें।",
        )
        steps = [
            {"label": _loc_text(lang, "1. Assess harvest / shelf-life window & weather risk", "1. Fasal/stock ki shelf life aur mausam check karein", "1. उपज की शेल्फ लाइफ और मौसम जोखिम जांचें"), "status": "immediate", "detail": "Separate Grade-A produce for immediate dispatch vs cold storage."},
            {"label": _loc_text(lang, "2. Check alternate mandis / FPOs / direct buyers", "2. Aas-paas ki mandi, FPO ya direct buyers se rate lein", "2. नजदीकी मंडी, FPO या सीधे खरीदारों से भाव लें"), "status": "immediate", "detail": "Compare mandi prices net of transport cost before committing."},
            {"label": _loc_text(lang, "3. Book cold storage or rapid transport", "3. Cold storage ya jaldi gaadi book karein", "3. कोल्ड स्टोरेज या तेज़ परिवहन बुक करें"), "status": "recommended", "detail": "Prevent distress sale by holding in cold storage if rates dip temporarily."},
        ]
        cust_msg = _loc_text(
            lang,
            f"Tell buyers: 'Grade-A {item_name} harvest/dispatch schedule updated due to field/weather conditions; confirm lot booking today.'",
            f"Buyers ko bolein: '{item_name} ki dispatch timing update hui hai; aaj ka lot confirm karein.'",
            f"खरीदारों से कहें: '{item_name} की डिलीवरी समय अपडेट हुई है; आज का लॉट कन्फर्म करें।'",
        )
        missing_q = _loc_text(
            lang,
            f"How much {item_name} ({unit}) is ready and how much moves per day?",
            f"Kitna {item_name} ({unit}) ready hai aur roz kitna nikalta hai?",
            f"कितना {item_name} ({unit}) तैयार है और रोज़ कितना बिकता है?",
        )
        return {
            "meaning": meaning, "steps": steps, "customer_message": cust_msg, "missing_question": missing_q,
            "inline_fields": [
                {"key": "on_hand_qty", "label": "Ready produce", "unit": unit},
                {"key": "daily_usage", "label": "Daily dispatch/spoilage", "unit": f"{unit}/day"},
            ],
        }

    if btype == "e-commerce":
        meaning = _loc_text(
            lang,
            f"For e-commerce, running short on {item_name} risks SLA penalties and listing suppression across channels. Balance channel stock, extend handling time or pause low-margin listings, and switch couriers if delayed.",
            f"E-commerce me {item_name} kam hone se Amazon/Flipkart/D2C par late-dispatch penalty lag sakti hai. Channel-wise stock check karein, handling time badhayein ya low-margin listing pause karein.",
            f"ई-कॉमर्स में {item_name} कम होने से डिलीवरी पेनल्टी और लिस्टिंग पर असर पड़ सकता है। चैनल के अनुसार स्टॉक जांचें और जरूरत पड़ने पर लिस्टिंग रोकें या हैंडलिंग टाइम बढ़ाएं।",
        )
        steps = [
            {"label": "1. Ring-fence FBA/marketplace vs D2C stock", "status": "immediate", "detail": "Prioritize channels with strict SLA penalty cutoffs."},
            {"label": "2. Extend handling time or switch to backorder/pause", "status": "immediate", "detail": "Pause ad spend on low-stock SKUs so you don't pay for cancelled orders."},
            {"label": "3. Evaluate express air/surface courier alternatives", "status": "recommended", "detail": "Keep delivery promise dates accurate across all storefronts."},
        ]
        cust_msg = _loc_text(
            lang,
            f"Update storefront notice: 'Dispatch for {item_name} takes +2–3 days due to supplier delay; pre-orders remain open.'",
            f"Storefront par update karein: '{item_name} ka dispatch 2–3 din late hoga.'",
            f"वेबसाइट पर अपडेट करें: '{item_name} का डिस्पैच 2-3 दिन देरी से होगा।'",
        )
        missing_q = _loc_text(
            lang,
            f"How many {unit} of {item_name} are sellable across channels and how many orders/day do you ship?",
            f"Sabhi channels par kitne {unit} {item_name} bache hain aur roz kitne orders aate hain?",
            f"सभी चैनलों पर कितने {unit} {item_name} बचे हैं और रोज़ कितने ऑर्डर आते हैं?",
        )
        return {
            "meaning": meaning, "steps": steps, "customer_message": cust_msg, "missing_question": missing_q,
            "inline_fields": [
                {"key": "on_hand_qty", "label": "Sellable stock", "unit": unit},
                {"key": "daily_usage", "label": "Orders per day", "unit": f"{unit}/day"},
            ],
        }

    # Manufacturer or Unknown/General
    is_unknown = btype in ("unknown", "service")
    assumption_note = (
        _loc_text(
            lang,
            "Assumed a general stock-and-replenishment model because business type was not specified (click the business profile chip to customize).",
            "Business type clear nahi tha, isliye general stock model maana gaya hai (upar profile chip par click karke badal sakte hain).",
            "व्यवसाय का प्रकार स्पष्ट नहीं था, इसलिए सामान्य स्टॉक मॉडल माना गया है (प्रोफ़ाइल चिप पर क्लिक करके बदलें)।",
        )
        if is_unknown
        else _loc_text(
            lang,
            f"For a manufacturer, a disruption on {item_name} can halt assembly lines and delay downstream finished-product customer orders. Protect shared components via BOM prioritization, safety buffers, warehouse transfers, and alternate qualified suppliers.",
            f"Manufacturing me {item_name} rukne se assembly line aur customer orders ruk sakte hain. BOM ke hisab se priority orders bachayein, doosre godown se transfer dekhein, aur backup supplier activate karein.",
            f"विनिर्माण में {item_name} रुकने से असेंबली लाइन और ग्राहक ऑर्डर रुक सकते हैं। BOM के अनुसार मुख्य ऑर्डर बचाएं, गोदाम ट्रांसफर देखें और बैकअप सप्लायर सक्रिय करें।",
        )
    )
    steps = [
        {"label": _loc_text(lang, f"1. Confirm outage duration & transit lots from {sup_hint}", f"1. {sup_hint} se outage duration aur raste me aane wala maal confirm karein", f"1. {sup_hint} से बाधा अवधि और रास्ते का माल कन्फर्म करें"), "status": "immediate", "detail": "Verify whether any shipments departed before the disruption."},
        {"label": _loc_text(lang, f"2. Ring-fence remaining {item_name} for high-margin / urgent orders", f"2. Bacha hua {item_name} urgent/high-margin orders ke liye reserve karein", f"2. बचा हुआ {item_name} जरूरी ऑर्डर के लिए सुरक्षित करें"), "status": "immediate", "detail": "Pause low-priority builds sharing the same bottleneck component."},
        {"label": _loc_text(lang, "3. Check secondary warehouses & pre-qualified backups", "3. Doosre warehouse aur alternate qualified suppliers check karein", "3. दूसरे गोदाम और वैकल्पिक सप्लायर जांचें"), "status": "immediate", "detail": "Compare air/road expedite lead times vs holding safety buffer."},
        {"label": _loc_text(lang, "4. Connect your sheet or upload stock + BOM CSV", "4. Exact order exposure ke liye Google Sheet ya CSV connect karein", "4. सटीक गणना के लिए Google Sheet या CSV जोड़ें"), "status": "recommended", "detail": "Unlocks BOM cascade, exact stockout date, and MILP options."},
    ]
    cust_msg = _loc_text(
        lang,
        f"Tell affected customers: 'Due to an upstream {item_name} disruption at {sup_hint}, we are prioritizing critical deliveries and will confirm revised ship dates within 24 hours.'",
        f"Customers ko bolein: '{sup_hint} par {item_name} ki rukawat ke karan hum urgent orders ko priority de rahe hain aur 24 ghante me pakki delivery date batayenge.'",
        f"ग्राहकों से कहें: '{sup_hint} पर {item_name} की समस्या के कारण हम जरूरी ऑर्डर को प्राथमिकता दे रहे हैं और 24 घंटे में नई तारीख बताएंगे।'",
    )
    missing_q = _loc_text(
        lang,
        f"How many {unit} of {item_name} are currently usable and how many {unit} are needed per day?",
        f"Abhi kitne {unit} {item_name} available hain aur roz kitne {unit} chahiye?",
        f"अभी कितने {unit} {item_name} उपलब्ध हैं और रोज़ कितने {unit} चाहिए?",
    )
    return {
        "meaning": assumption_note,
        "steps": steps,
        "customer_message": cust_msg,
        "missing_question": missing_q,
        "assumption_made": assumption_note if is_unknown else None,
        "inline_fields": [
            {"key": "on_hand_qty", "label": _loc_text(lang, "Current stock", "Maujooda stock", "वर्तमान स्टॉक"), "unit": unit},
            {"key": "daily_usage", "label": _loc_text(lang, "Daily usage", "Roz ki khapat", "दैनिक खपत"), "unit": f"{unit}/day"},
        ],
    }


def build_provisional_or_estimated_brief(
    *,
    parsed: dict[str, Any],
    business_profile: dict[str, Any],
    assumptions: dict[str, Any],
    user_name: str,
    dataset_version: str,
    authenticated: bool,
    tz_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """
    Build a rich provisional brief when workspace lacks matching records, OR compute real
    days-of-stock / stockout date / Fastest-Cheapest-Balanced options if user entered
    inline stock & daily usage numbers (e.g. '15 bags, 6 per day').
    Never invents quantities, prices, or supplier names!
    """
    lang = parsed.get("language", "en")
    btype = business_profile.get("businessType", "unknown")
    items = parsed.get("items_extracted") or parsed.get("item_words") or ["item"]
    item_name = items[0] if items else "item"
    unit = str(assumptions.get("unit") or parsed.get("unit") or "units")
    event = parsed.get("event") or "shutdown"
    duration_days = int(assumptions.get("disruption_duration_days") or parsed.get("stated_duration_days") or 7)
    guidance = get_playbook_guidance(business_profile=business_profile, parsed=parsed)

    # Check if user supplied inline numbers (on_hand_qty & daily_usage) either directly or via parsed
    on_hand = assumptions.get("on_hand_qty")
    if on_hand is None:
        on_hand = assumptions.get("plant_usable_stock")
    if on_hand is None:
        on_hand = parsed.get("on_hand_qty")

    daily_use = assumptions.get("daily_usage")
    if daily_use is None:
        daily_use = assumptions.get("daily_demand")
    if daily_use is None:
        daily_use = parsed.get("daily_usage")

    understood_profile_line = f"Understood: {business_profile.get('summary_line') or btype}"
    understood_problem_line = _format_understood_problem(parsed)

    if on_hand is not None and daily_use is not None and float(daily_use) > 0:
        oh = float(on_hand)
        du = float(daily_use)
        dos = round(oh / du, 2)
        try:
            today_d = datetime.now(ZoneInfo(tz_name)).date()
        except Exception:
            today_d = date.today()
        full_days = int(oh // du)
        # End-of-day consumption: if 15 bags, 6/day -> Day 0 (today): 15-6=9, Day 1: 9-6=3, Day 2: 3-6=-3 (runs out on Day 3 / day offset = full_days)
        stockout_dt = today_d + timedelta(days=full_days)
        stockout_str = f"{stockout_dt.strftime('%A')} ({stockout_dt.isoformat()})"

        # Compute cover options (no invented prices or supplier names!)
        cover_days = 7 if business_profile.get("perishable") or btype in ("restaurant/food", "retail shop", "pharmacy") else max(duration_days, 7)
        balanced_qty = float(math.ceil(max(du, cover_days * du - oh)))
        cheapest_qty = float(math.ceil(max(du, 2.0 * du)))
        fastest_qty = balanced_qty

        at_risk = dos <= duration_days or dos <= 5.0
        badge = "AT RISK" if at_risk else "OK"
        v_status = "infeasible" if dos < 3.0 else ("conditional" if at_risk else "feasible")

        if at_risk:
            verdict_text = _loc_text(
                lang,
                f"At risk: {item_name} has {dos:g} days of stock ({oh:g} {unit} at {du:g} {unit}/day) and runs out on {stockout_str}. Buy {balanced_qty:g} {unit} for {cover_days}-day cover or {cheapest_qty:g} {unit} as a low-cash bridge lot today.",
                f"At risk: {item_name} sirf {dos:g} din chalega ({oh:g} {unit}, roz {du:g} {unit}) aur {stockout_str} ko khatam ho jayega. Aaj hi {balanced_qty:g} {unit} ({cover_days} din ke liye) ya kam budget me {cheapest_qty:g} {unit} bridge lot mangwayein.",
                f"जोखिम में: {item_name} केवल {dos:g} दिन चलेगा ({oh:g} {unit}, रोज़ {du:g} {unit}) और {stockout_str} को खत्म हो जाएगा। आज ही {balanced_qty:g} {unit} ({cover_days} दिन के लिए) या कम नकदी में {cheapest_qty:g} {unit} मंगवाएं।",
            )
        else:
            verdict_text = _loc_text(
                lang,
                f"Covered for now: {item_name} has {dos:g} days of stock ({oh:g} {unit} at {du:g} {unit}/day), lasting past your {duration_days}-day window until {stockout_str}.",
                f"Abhi surakshit: {item_name} ka stock {dos:g} din chalega ({oh:g} {unit}, roz {du:g} {unit}), jo {duration_days} din ki rukawat paar kar lega ({stockout_str} tak).",
                f"अभी सुरक्षित: {item_name} का स्टॉक {dos:g} दिन चलेगा ({oh:g} {unit}, रोज़ {du:g} {unit}), जो {duration_days} दिन की बाधा को संभाल लेगा।",
            )

        rec_action = _loc_text(
            lang,
            f"Restock {balanced_qty:g} {unit} of {item_name} today (or {cheapest_qty:g} {unit} small bridge lot) before {stockout_str}",
            f"{stockout_str} se pehle aaj {item_name} ke {balanced_qty:g} {unit} (ya {cheapest_qty:g} {unit} chhoti lot) local supplier se lein",
            f"{stockout_str} से पहले आज {item_name} के {balanced_qty:g} {unit} (या {cheapest_qty:g} {unit} छोटी खेप) स्थानीय सप्लायर से लें",
        )

        alternatives = [
            {
                "label": f"FASTEST: Same-day local pickup ({fastest_qty:g} {unit})",
                "status": "feasible",
                "detail": f"Arrives {today_d.isoformat()} (today) · Prevents immediate stockout for 2 days · Price: confirm local spot rate",
            },
            {
                "label": f"CHEAPEST (Low-cash): Small bridge lot ({cheapest_qty:g} {unit})",
                "status": "feasible",
                "detail": f"Arrives {(today_d + timedelta(days=1)).isoformat()} · Keeps cash free & limits wastage · Price: confirm wholesale rate",
            },
            {
                "label": f"BALANCED: {cover_days}-day replenishment ({balanced_qty:g} {unit})",
                "status": "recommended",
                "detail": f"Arrives {(today_d + timedelta(days=1)).isoformat()} · Covers {cover_days} days at {du:g} {unit}/day · Price: per your sheet/vendor",
            },
            {
                "label": "DO NOTHING: Wait for current supplier",
                "status": "infeasible" if at_risk else "feasible",
                "detail": f"Runs out on {stockout_str} ({dos:g} days cover) · Misses daily sales of {du:g} {unit}/day",
            },
        ]

        now_ts = datetime.now(timezone.utc).isoformat()
        evidence = [
            {"label": f"{item_name} on-hand (entered)", "value": f"{oh:g} {unit}", "source": "user_assumption", "source_type": "user_assumption", "observed_at": now_ts},
            {"label": f"{item_name} daily usage (entered)", "value": f"{du:g} {unit}/day", "source": "user_assumption", "source_type": "user_assumption", "observed_at": now_ts},
            {"label": "Computed days of stock", "value": f"{dos:g} days (runs out {stockout_dt.isoformat()})", "source": "calculation_engine", "source_type": "computed", "observed_at": now_ts},
        ]

        unres = [
            f"Using typed numbers ({oh:g} {unit} on hand, {du:g} {unit}/day); connect your sheet or upload CSV for official multi-item & supplier pricing sync.",
        ]
        if guidance.get("pharmacist_note"):
            unres.append(guidance["pharmacist_note"])
        if guidance.get("assumption_made"):
            unres.append(guidance["assumption_made"])

        statistics = [
            {"label": "Days of Stock", "value": f"{dos:g} days", "note": f"{oh:g} {unit} ÷ {du:g}/day"},
            {"label": "Stock-out Date", "value": stockout_dt.isoformat(), "note": stockout_dt.strftime("%A")},
            {"label": "Daily Usage", "value": f"{du:g} {unit}/day", "note": "Entered rate"},
            {"label": "Recommended Reorder", "value": f"{balanced_qty:g} {unit}", "note": f"{cover_days}-day cover"},
            {"label": "Min-Cash Bridge Lot", "value": f"{cheapest_qty:g} {unit}", "note": "2-day cash saver"},
        ]
        return {
            "authenticated": authenticated,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": understood_problem_line,
            "matched_sku": None,
            "verdict_status": v_status,
            "badge_label": badge,
            "provisional": True,
            "days_of_stock": dos,
            "stockout_date": stockout_dt.isoformat(),
            "verdict_text": verdict_text,
            "bottleneck": f"{item_name}: {oh:g} {unit} ÷ {du:g} {unit}/day = {dos:g} days of stock (stock-out {stockout_str}).",
            "statistics": statistics,
            "recommended_action": {
                "action": rec_action,
                "qty": balanced_qty,
                "unit": unit,
                "owner": user_name,
                "deadline": stockout_str,
            },
            "customer_message": guidance["customer_message"],
            "pharmacist_note": guidance.get("pharmacist_note"),
            "affected_dishes": guidance.get("affected_dishes", []),
            "alternatives": alternatives,
            "evidence": evidence,
            "unresolved_assumptions": unres,
            "stale_warnings": [],
            "reversal_condition": _loc_text(
                lang,
                f"Reverses if current supplier resumes before {stockout_dt.isoformat()} or actual daily usage drops below {du:g} {unit}/day.",
                f"Agar supplier {stockout_dt.isoformat()} se pehle delivery shuru kar de ya daily sale {du:g} {unit} se kam ho jaye to decision badal jayega.",
                f"यदि सप्लायर {stockout_dt.isoformat()} से पहले डिलीवरी शुरू कर दे तो निर्णय बदल जाएगा।",
            ),
            "editable_assumptions": [
                {"field": "disruption_duration_days", "label": "Outage duration", "value": duration_days, "unit": "days"},
                {"field": "on_hand_qty", "label": "On-hand stock", "value": oh, "unit": unit},
                {"field": "daily_usage", "label": "Daily usage", "value": du, "unit": f"{unit}/day"},
            ],
            "missing_fact": None,
            "dataset_version": dataset_version,
        }

    # No workspace data & no inline numbers yet -> Provisional Brief (never refuses, never invents numbers!)
    provisional_banner = _loc_text(
        lang,
        "Based on your description — not yet checked against your data",
        "Based on your description — not yet checked against your data (aapke sheet/stock se check hona baaki hai)",
        "आपके विवरण के आधार पर — अभी आपके डेटा से जांच नहीं हुई है",
    )
    verdict_text = f"{provisional_banner}: {guidance['meaning']}"
    unres = [
        _loc_text(
            lang,
            "No live stock, daily sales rate, or supplier pricing exists in this workspace yet — no numbers or suppliers were invented.",
            "Is workspace me abhi live stock ya supplier data nahi hai — koi bhi fake number ya supplier naam nahi banaya gaya hai.",
            "इस कार्यक्षेत्र में अभी लाइव स्टॉक या सप्लायर डेटा नहीं है — कोई काल्पनिक संख्या नहीं जोड़ी गई है।",
        ),
        guidance["customer_message"],
    ]
    if guidance.get("pharmacist_note"):
        unres.append(guidance["pharmacist_note"])
    if guidance.get("assumption_made"):
        unres.append(guidance["assumption_made"])

    is_explicit_transfer = parsed.get("requested_qty") is not None and parsed.get("problem_type") in ("stock_coverage", "order_check")
    missing_field_name = "plant_usable_stock" if is_explicit_transfer else "inline_stock_and_usage"
    missing_q_final = (
        f"How many usable unreserved {unit} of {item_name} are currently at the plant?"
        if is_explicit_transfer
        else guidance["missing_question"]
    )
    days_hint = parsed.get("days_until_stockout_hint")
    ptype_lbl = parsed.get("problemType", "stock running out")
    provisional_stats = _build_provisional_statistics(
        btype=btype,
        ptype_lbl=ptype_lbl,
        item_name=item_name,
        unit=unit,
        days_hint=days_hint,
        duration_days=duration_days,
        guidance=guidance,
    )
    return {
        "authenticated": authenticated,
        "parsed": parsed,
        "language": lang,
        "business_profile": business_profile,
        "understood_profile_line": understood_profile_line,
        "understood_problem_line": understood_problem_line,
        "matched_sku": None,
        "verdict_status": "conditional",
        "badge_label": "NEEDS DATA",
        "provisional": True,
        "add_entity_prompt": True,
        "provisional_label": provisional_banner,
        "verdict_text": verdict_text,
        "bottleneck": _loc_text(
            lang,
            f"Workspace has no recorded balance or daily usage for {item_name} yet — enter the missing numbers below for an exact calculation, or connect your sheet.",
            f"Workspace me {item_name} ka stock aur roz ki bikri/khapat darj nahi hai — neeche numbers dalein ya sheet connect karein.",
            f"कार्यक्षेत्र में {item_name} का स्टॉक और दैनिक खपत दर्ज नहीं है — सटीक गणना के लिए नीचे संख्याएँ भरें या शीट जोड़ें।",
        ),
        "statistics": provisional_stats,
        "recommended_action": {
            "action": guidance["steps"][0]["label"],
            "qty": None,
            "unit": unit,
            "owner": user_name,
            "deadline": _loc_text(lang, "Today", "Aaj hi", "आज ही"),
        },
        "customer_message": guidance["customer_message"],
        "pharmacist_note": guidance.get("pharmacist_note"),
        "affected_dishes": guidance.get("affected_dishes", []),
        "alternatives": guidance["steps"],
        "evidence": [],
        "unresolved_assumptions": unres,
        "stale_warnings": [],
        "reversal_condition": _loc_text(
            lang,
            "Entering your current stock and daily usage (or connecting Google Sheets / uploading CSV) replaces this provisional brief with exact stockout dates and replenishment options.",
            "Apna bacha hua stock aur roz ki bikri bharne (ya Google Sheet / CSV jodne) par turant exact stockout date aur options mil jayenge.",
            "वर्तमान स्टॉक और दैनिक खपत भरने (या Google Sheet / CSV जोड़ने) पर तुरंत सटीक तारीख और विकल्प मिलेंगे।",
        ),
        "editable_assumptions": [
            {"field": "disruption_duration_days", "label": "Expected outage", "value": duration_days, "unit": "days"},
        ],
        "missing_fact": {
            "field": missing_field_name,
            "question": missing_q_final,
            "why": _loc_text(
                lang,
                "Those numbers let Relay compute exact days of stock, stock-out date, and Fastest / Cheapest / Balanced options.",
                "In numbers se Relay exact din, stock khatam hone ki tareekh, aur Fastest / Cheapest / Balanced options nikal lega.",
                "इन संख्याओं से रिले सटीक दिन, स्टॉक खत्म होने की तारीख और विकल्प निकाल लेगा।",
            ),
            **({"inline_fields": guidance["inline_fields"]} if not is_explicit_transfer else {}),
        },
        "dataset_version": dataset_version,
    }


def _build_provisional_statistics(
    *,
    btype: str,
    ptype_lbl: str,
    item_name: str,
    unit: str,
    days_hint: Optional[float],
    duration_days: int,
    guidance: dict[str, Any],
) -> list[dict[str, str]]:
    """Generate problem- and business-tailored operational benchmark statistics without inventing sheet figures."""
    stats: list[dict[str, str]] = []
    if days_hint is not None:
        stats.append({"label": "Reported Runway", "value": f"~{days_hint:g} days", "note": "From your description"})
    else:
        stats.append({"label": "Assumed Disruption", "value": f"{duration_days} days", "note": "Editable benchmark"})

    if btype == "pharmacy":
        stats.extend([
            {"label": "Substitution Rule", "value": "Same Salt Only", "note": "Pharmacist confirm required"},
            {"label": "Safety Buffer Target", "value": "5–7 days", "note": "Fast-moving OTC/Rx"},
            {"label": "Expiry Control", "value": "FEFO", "note": "Nearest expiry first"},
        ])
    elif btype == "restaurant/food":
        dishes = guidance.get("affected_dishes") or []
        stats.extend([
            {"label": "Menu Dishes Affected", "value": f"{len(dishes) or 'All using'} dishes", "note": ", ".join(dishes[:2]) or item_name},
            {"label": "Shelf Life Window", "value": "2–3 days", "note": "Perishable spoilage limit"},
            {"label": "Safe Reorder Lot", "value": "1–2 days usage", "note": "Avoid wastage"},
        ])
    elif btype == "retail shop":
        stats.extend([
            {"label": "Suggested Cover", "value": "5–7 days", "note": "Fast-moving staple"},
            {"label": "Low-Cash Bridge Lot", "value": "2–3 days sales", "note": "Keeps working capital free"},
            {"label": "Stockout Risk", "value": "High" if (days_hint is not None and days_hint <= 3) else "Medium", "note": "Footfall & repeat buyer impact"},
        ])
    elif btype == "agriculture":
        stats.extend([
            {"label": "Cold-Storage Window", "value": "3–7 days", "note": "Quality preservation"},
            {"label": "Channel Split", "value": "Mandi + FPO", "note": "Compare net price after freight"},
            {"label": "Spoilage Risk", "value": "High", "note": "Weather & transit sensitive"},
        ])
    elif btype == "e-commerce":
        stats.extend([
            {"label": "SLA Risk", "value": "Late-dispatch penalty", "note": "Ring-fence marketplace stock"},
            {"label": "Buffer Handling Time", "value": "+2–3 days", "note": "Prevent cancellation rate spike"},
            {"label": "Ad Spend Action", "value": "Pause low-stock SKUs", "note": "Protect ROAS"},
        ])
    else:
        stats.extend([
            {"label": "Target Safety Buffer", "value": "5–10 days", "note": "Lead-time + demand buffer"},
            {"label": "Mitigation Split", "value": "Fastest / Cheapest / Balanced", "note": "Compare cost vs arrival"},
            {"label": "Exact Data Needed", "value": f"Stock + {unit}/day", "note": "Unlocks exact stockout date"},
        ])

    if ptype_lbl == "price increase":
        stats.append({"label": "Lot Sizing Strategy", "value": "3–5d smaller lots", "note": "Wait out spot price spike"})
    elif ptype_lbl == "cash shortage for purchasing":
        stats.append({"label": "Cash Allocation", "value": "70% fast-movers", "note": "30% core safety items"})
    elif ptype_lbl == "demand spike/festival rush":
        stats.append({"label": "Festival Uplift", "value": "+35% to +50%", "note": "Typical peak-day multiplier"})
    return stats


def build_workspace_analytics_or_advisor_brief(
    *,
    conn,
    user: Any,
    query: str,
    parsed: dict[str, Any],
    business_profile: dict[str, Any],
    sim_result: Any,
    resilience_data: Optional[dict[str, Any]] = None,
    forecast_data: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """
    Answer broad analytical, supplier, KPI, forecast, what-if, or general supply-chain strategy questions
    with exact computed workspace statistics (when data exists) + domain guidance.
    Returns None if query should go through the standard item/disruption pipeline instead.
    """
    low = query.lower()
    lang = parsed.get("language", "en")
    understood_profile_line = f"Understood: {business_profile.get('summary_line') or business_profile.get('businessType')}"

    is_supplier_q = any(k in low for k in ("resilience", "riskiest supplier", "best supplier", "which supplier", "supplier health", "otd", "kaun sa supplier", "sabse risky supplier"))
    is_kpi_q = any(k in low for k in ("revenue at risk", "margin", "how many orders", "which orders", "all shortages", "at risk products", "overall status", "kpis", "dashboard", "kitna nuksan", "kitne order", "kitna revenue"))
    is_forecast_q = any(k in low for k in ("forecast", "anomaly", "anomalies", "demand trend", "festival uplift", "agla mahina", "aane wale din"))
    is_whatif_demand = "what if" in low and any(k in low for k in ("demand", "double", "2x", "surge", "50%", "increase", "badh"))
    is_advisor_q = any(k in low for k in ("safety stock", "eoq", "reorder point", "formula", "how to reduce", "kaise kam karein", "kaise bachaye", "tips", "strategy", "advice", "fifo", "fefo", "difference between", "explain", "kya hota hai"))

    if not any((is_supplier_q, is_kpi_q, is_forecast_q, is_whatif_demand, is_advisor_q)):
        return None

    has_sim_data = bool(sim_result and sim_result.product_runways)

    # 1. Supplier resilience & ranking question
    if is_supplier_q and resilience_data and resilience_data.get("suppliers"):
        sups = resilience_data["suppliers"]
        sorted_risk = sorted(sups, key=lambda s: float(s.get("resilience_score", 100)))
        riskiest = sorted_risk[0]
        strongest = sorted_risk[-1]
        stats = [
            {"label": "Riskiest Supplier", "value": f"{riskiest['name']} ({riskiest['code']})", "note": f"Resilience {riskiest['resilience_score']}/100"},
            {"label": "Strongest Supplier", "value": f"{strongest['name']} ({strongest['code']})", "note": f"Resilience {strongest['resilience_score']}/100"},
            {"label": "Total Monitored", "value": f"{len(sups)} suppliers", "note": f"{sum(1 for s in sups if s['status']=='active')} active"},
            {"label": "Riskiest Lead Time", "value": f"{riskiest['lead_time_days']} days", "note": f"OTD {round(float(riskiest['otd_score'])*100)}%"},
        ]
        verdict = _loc_text(
            lang,
            f"Highest-risk supplier is {riskiest['name']} ({riskiest['code']}, resilience {riskiest['resilience_score']}/100, OTD {round(float(riskiest['otd_score'])*100)}%, {riskiest['lead_time_days']}d lead time). Strongest backup is {strongest['name']} ({strongest['resilience_score']}/100).",
            f"Sabse zyada risk {riskiest['name']} ({riskiest['code']}) me hai — resilience score {riskiest['resilience_score']}/100, OTD {round(float(riskiest['otd_score'])*100)}%, lead time {riskiest['lead_time_days']} din. Sabse strong backup {strongest['name']} ({strongest['resilience_score']}/100) hai.",
            f"सबसे अधिक जोखिम {riskiest['name']} ({riskiest['code']}) में है — रेजिलिएंस स्कोर {riskiest['resilience_score']}/100। सबसे मजबूत बैकअप {strongest['name']} ({strongest['resilience_score']}/100) है।",
        )
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Supplier risk & resilience comparison",
            "matched_sku": None,
            "verdict_status": "conditional",
            "badge_label": "AT RISK" if float(riskiest["resilience_score"]) < 75 else "OK",
            "verdict_text": verdict,
            "bottleneck": f"35% OTD + 25% Quality + 20% Capacity Headroom + 20% Diversification across {len(sups)} suppliers.",
            "statistics": stats,
            "recommended_action": {
                "action": f"Pre-qualify backup volume with {strongest['name']} and monitor {riskiest['code']}",
                "qty": None,
                "owner": user.name,
                "deadline": "Immediate",
            },
            "alternatives": [
                {
                    "label": f"{s['code']} · {s['name']}",
                    "status": "infeasible" if float(s["resilience_score"]) < 75 else "feasible",
                    "detail": f"Resilience {s['resilience_score']}/100 · OTD {round(float(s['otd_score'])*100)}% · Lead {s['lead_time_days']}d · Status: {s['status']}",
                }
                for s in sorted_risk[:5]
            ],
            "evidence": [
                {"label": s["name"], "value": f"Score {s['resilience_score']}/100", "source": "supplier_resilience", "source_type": "official_record"}
                for s in sorted_risk[:4]
            ],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Improves if OTD rises or backup supplier capacity is activated.",
            "missing_fact": None,
            "dataset_version": sim_result.dataset_version if sim_result else "v1",
        }

    # 2. Forecast / trend question
    if is_forecast_q and forecast_data and forecast_data.get("status") == "ok":
        series = forecast_data.get("forecast_series") or []
        avg_fc = round(sum(float(p.get("forecast", 0.0)) for p in series) / max(1, len(series)), 1)
        peak_fc = max(series, key=lambda p: float(p.get("forecast", 0.0))) if series else None
        anoms = forecast_data.get("anomalies") or []
        metrics = forecast_data.get("metrics") or {}
        stats = [
            {"label": "Forecast SKU", "value": str(forecast_data.get("sku")), "note": str(forecast_data.get("warehouse_code"))},
            {"label": "30d Avg Daily Demand", "value": f"{avg_fc:g} units/day", "note": "Fourier-AR(7) + Festival"},
            {"label": "Peak Forecast Day", "value": f"{peak_fc['forecast']:g}u" if peak_fc else "N/A", "note": peak_fc["date"] if peak_fc else ""},
            {"label": "Anomalies Detected", "value": f"{len(anoms)}", "note": "|z| >= 2.5 threshold"},
        ]
        verdict = _loc_text(
            lang,
            f"30-day demand forecast for {forecast_data.get('sku')} averages {avg_fc:g} units/day" + (f", peaking at {peak_fc['forecast']:g}u on {peak_fc['date']}." if peak_fc else "."),
            f"{forecast_data.get('sku')} ka 30-din ka demand forecast average {avg_fc:g} units/day hai" + (f", peak {peak_fc['date']} ko {peak_fc['forecast']:g}u rahega." if peak_fc else "."),
            f"{forecast_data.get('sku')} का 30-दिन का औसत मांग पूर्वानुमान {avg_fc:g} यूनिट/दिन है।",
        )
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Demand forecast & anomaly analysis",
            "matched_sku": str(forecast_data.get("sku")),
            "verdict_status": "feasible",
            "badge_label": "OK",
            "verdict_text": verdict,
            "bottleneck": f"Holdout MAPE: {metrics.get('model_mape_pct', 'N/A')}% vs Seasonal-Naive {metrics.get('naive_mape_pct', 'N/A')}% (MAE improvement {metrics.get('mae_improvement_pct', 'N/A')}%).",
            "statistics": stats,
            "recommended_action": {"action": f"Align replenishment to {avg_fc:g} units/day baseline + peak buffer", "qty": avg_fc, "owner": user.name, "deadline": "Next 30 days"},
            "alternatives": [
                {"label": f"Peak Day ({peak_fc['date']})" if peak_fc else "Baseline", "status": "feasible", "detail": f"Expected {peak_fc['forecast']:g} units (80% PI: {peak_fc.get('pi80_low', '')}–{peak_fc.get('pi80_high', '')})" if peak_fc else ""},
            ],
            "evidence": [],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Reverses if unscheduled festival promotions shift demand > 25%.",
            "missing_fact": None,
            "dataset_version": sim_result.dataset_version if sim_result else "v1",
        }

    # 3. KPI / Exposure / Overall Status question (or What-if demand surge on workspace)
    if (is_kpi_q or is_whatif_demand) and has_sim_data:
        k = sim_result.kpis
        stats = [
            {"label": "Revenue at Risk", "value": f"₹{k.revenue_at_risk:,.0f}", "note": f"{k.exposed_orders_count} exposed orders"},
            {"label": "Projected Saved", "value": f"₹{k.projected_revenue_saved:,.0f}", "note": "With approved actions"},
            {"label": "Products at Risk", "value": f"{k.products_at_risk_count} / {k.total_products_count}", "note": f"{k.open_shortages_count} shortages"},
            {"label": "Mitigation Cost", "value": f"₹{k.incremental_cost:,.0f}", "note": f"Net margin impact ₹{k.net_margin_effect:,.0f}"},
            {"label": "CO₂e Delta", "value": f"{k.total_co2_kg_action - k.total_co2_kg_no_action:+.1f} kg", "note": "GLEC freight basis"},
        ]
        badge = "AT RISK" if k.open_shortages_count > 0 or k.products_at_risk_count > 0 else "OK"
        verdict = _loc_text(
            lang,
            f"{sim_result.briefing_headline} Revenue at risk is ₹{k.revenue_at_risk:,.0f} across {k.exposed_orders_count} exposed orders and {k.products_at_risk_count} at-risk products.",
            f"{sim_result.briefing_headline} Kul ₹{k.revenue_at_risk:,.0f} ka revenue risk par hai ({k.exposed_orders_count} orders, {k.products_at_risk_count} products at risk).",
            f"{sim_result.briefing_headline} कुल ₹{k.revenue_at_risk:,.0f} राजस्व जोखिम में है ({k.exposed_orders_count} ऑर्डर प्रभावित)।",
        )
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Workspace KPI & exposure analysis",
            "matched_sku": sim_result.component_shortages[0].component_sku if sim_result.component_shortages else None,
            "verdict_status": "infeasible" if k.open_shortages_count > 0 else "feasible",
            "badge_label": badge,
            "verdict_text": verdict,
            "bottleneck": sim_result.briefing_subtext,
            "statistics": stats,
            "recommended_action": {
                "action": "Review Decision Queue and approve top mitigation option" if k.open_shortages_count > 0 else "Operations healthy; continue monitoring",
                "qty": sim_result.component_shortages[0].shortfall_qty if sim_result.component_shortages else 0.0,
                "owner": user.name,
                "deadline": sim_result.component_shortages[0].first_shortage_date if sim_result.component_shortages else sim_result.scenario.horizon_start,
            },
            "alternatives": [
                {
                    "label": f"{r.sku} ({r.name})",
                    "status": "infeasible" if r.risk_level in ("Critical", "High") else "feasible",
                    "detail": f"{r.days_of_stock:g}d stock · {r.risk_level} · ₹{r.exposed_revenue:,.0f} exposed",
                }
                for r in sim_result.product_runways[:5]
            ],
            "evidence": [],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Approving recommended mitigations updates stock runways immediately.",
            "missing_fact": None,
            "dataset_version": sim_result.dataset_version,
        }

    # 4. General Supply Chain Strategy / Formula / Operations Q&A (works in any workspace, empty or populated!)
    if is_advisor_q:
        stats = [
            {"label": "Safety Stock Formula", "value": "Z × σ_d × √L", "note": "Or Max(Usage×Lead) − Avg(Usage×Lead)"},
            {"label": "Reorder Point (ROP)", "value": "(Daily Usage × Lead) + SS", "note": "Trigger order when stock <= ROP"},
            {"label": "Days of Stock", "value": "On-Hand ÷ Daily Usage", "note": "Flag < 5d as High Risk"},
            {"label": "Target Service Level", "value": "95% (Z = 1.65)", "note": "99% for critical medicines/A-items"},
        ]
        if has_sim_data:
            k = sim_result.kpis
            stats.append({"label": "Current Workspace Risk", "value": f"₹{k.revenue_at_risk:,.0f}", "note": f"{k.open_shortages_count} open shortages"})

        verdict = _loc_text(
            lang,
            f"For a {business_profile.get('businessType', 'supply')} business: keep Days of Stock above supplier lead time + 3–5 days safety buffer (ROP = Daily Usage × Lead Time + Safety Stock), split fast-movers (70% cash) from slow-movers, and maintain 1 pre-qualified local backup vendor.",
            f"{business_profile.get('businessType', 'Business')} ke liye stockout rokne ka rule: Reorder Point = (Roz ki bikri × Supplier lead time) + 3–5 din ka safety buffer. Fast-moving items par 70% cash lagayein aur kam se kam 1 local backup supplier ready rakhein.",
            f"स्टॉकआउट रोकने का सूत्र: रीऑर्डर पॉइंट = (दैनिक खपत × लीड टाइम) + 3–5 दिन का सेफ्टी बफर। तेज़ बिकने वाले सामान पर 70% नकदी रखें और 1 स्थानीय बैकअप सप्लायर तैयार रखें।",
        )
        return {
            "authenticated": bool(user),
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Supply strategy & inventory statistics guidance",
            "matched_sku": None,
            "verdict_status": "feasible",
            "badge_label": "OK",
            "verdict_text": verdict,
            "bottleneck": "ABC prioritization (focus working capital on top-20% fast movers) + FEFO/FIFO expiry hygiene.",
            "statistics": stats,
            "recommended_action": {
                "action": "Apply Reorder Point = (Daily Usage × Lead Time) + Safety Stock on top fast-moving items",
                "qty": None,
                "owner": getattr(user, "name", "Planner"),
                "deadline": "Today",
            },
            "alternatives": [
                {"label": "1. ABC Classification", "status": "recommended", "detail": "80% revenue comes from ~20% A-items — keep 7d buffer on A-items, 3d on C-items."},
                {"label": "2. Dual-Sourcing Backup", "status": "feasible", "detail": "Keep 1 local backup supplier for top items even if 5–10% costlier."},
                {"label": "3. Smaller Frequent Lots", "status": "feasible", "detail": "Buy 3–5 day lots for perishables/tight cash flow to cut spoilage & lock-in."},
            ],
            "evidence": [],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Connect Google Sheets or enter stock + daily usage to compute exact SKU numbers.",
            "missing_fact": None,
            "dataset_version": sim_result.dataset_version if sim_result else "v0",
        }

    return None

