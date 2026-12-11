import type { Locale } from "./types";

export const DICTIONARY: Record<Locale, Record<string, string>> = {
  en: {
    appTitle: "Relay",
    appSubtitle: "Supply Disruption Ledger",
    navOverview: "Overview",
    navScenarioLab: "Scenario Lab",
    navDecisions: "Decisions",
    navForecast: "Forecast & Risk",
    navData: "Data & Imports",
    navIntegrations: "Alerts & Sync",
    navReports: "Reports",
    navSupplierPortal: "Supplier Portal",
    datelinePrefix: "Operations Dispatch",
    activeScenario: "Active Scenario",
    revenueAtRisk: "Revenue at risk",
    projectedSaved: "Projected saved",
    incrementalCost: "Incremental cost",
    productsAtRisk: "Products at risk",
    stockRunwayTitle: "Stock Runway",
    stockRunwaySub: "Calendar-aligned stock traces. Vertical rule marks scenario start. Select any row to inspect daily inventory math.",
    decisionQueueTitle: "Urgent Decisions",
    reviewDecisions: "Review shortage queue",
    askRelay: "Ask Relay",
    demoBanner: "Isolated Presentation Demo",
    resetDemo: "Reset Demo Snapshot",
    darkMode: "Dark mode",
    lightMode: "Light mode",
    healthy: "Healthy",
    safetyBreach: "Safety buffer breach",
    shortage: "Unfulfilled shortage",
    recovered: "Recovered (with action)",
    noStockoutLabel: "None projected",
    openShortageOne: "1 shortage",
    openShortageMany: "{n} shortages",
    orderLateOne: "1 late order",
    orderLateMany: "{n} late orders",
  },
  hi: {
    appTitle: "रिले (Relay)",
    appSubtitle: "आपूर्ति बाधा लेजर",
    navOverview: "सारांश",
    navScenarioLab: "परिदृश्य प्रयोगशाला",
    navDecisions: "निर्णय कतार",
    navForecast: "पूर्वानुमान व जोखिम",
    navData: "डेटा व आयात",
    navIntegrations: "अलर्ट व सिंक",
    navReports: "रिपोर्ट",
    navSupplierPortal: "आपूर्तिकर्ता पोर्टल",
    datelinePrefix: "परिचालन प्रेषण",
    activeScenario: "सक्रिय परिदृश्य",
    revenueAtRisk: "जोखिम में राजस्व",
    projectedSaved: "अनुमानित बचत",
    incrementalCost: "अतिरिक्त लागत",
    productsAtRisk: "जोखिम वाले उत्पाद",
    stockRunwayTitle: "स्टॉक रनवे",
    stockRunwaySub: "कैलेंडर-आधारित स्टॉक रेखाएँ। ऊर्ध्वाधर रेखा परिदृश्य आरंभ दर्शाती है। दैनिक गणना देखने के लिए पंक्ति चुनें।",
    decisionQueueTitle: "तत्काल निर्णय",
    reviewDecisions: "कमी की समीक्षा करें",
    askRelay: "रिले से पूछें",
    demoBanner: "पृथक प्रस्तुति डेमो",
    resetDemo: "डेमो रीसेट करें",
    darkMode: "डार्क मोड",
    lightMode: "लाइट मोड",
    healthy: "सुरक्षित स्टॉक",
    safetyBreach: "सेफ्टी बफर उल्लंघन",
    shortage: "अपूर्ण मांग (कमी)",
    recovered: "सुधार (कार्रवाई सहित)",
    noStockoutLabel: "कोई कमी अनुमानित नहीं",
    openShortageOne: "1 कमी",
    openShortageMany: "{n} कमियाँ",
    orderLateOne: "1 विलंबित ऑर्डर",
    orderLateMany: "{n} विलंबित ऑर्डर",
  },
};

export function t(locale: Locale, key: string, vars?: Record<string, string | number>): string {
  let str = DICTIONARY[locale]?.[key] ?? DICTIONARY.en[key] ?? key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      str = str.replace(`{${k}}`, String(v));
    }
  }
  return str;
}

export function formatCurrency(amount: number, locale: Locale = "en", currency = "INR"): string {
  const numLocale = locale === "hi" ? "hi-IN" : "en-IN";
  return new Intl.NumberFormat(numLocale, {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatShortDate(iso: string, locale: Locale = "en"): string {
  const dt = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(dt.getTime())) return iso;
  return new Intl.DateTimeFormat(locale === "hi" ? "hi-IN" : "en-GB", {
    day: "numeric",
    month: "short",
  }).format(dt);
}

export function formatPlural(
  locale: Locale,
  count: number,
  oneKey: string,
  manyKey: string
): string {
  return count === 1 ? t(locale, oneKey, { n: count }) : t(locale, manyKey, { n: count });
}
