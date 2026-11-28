"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { Language, TranslationDictionary, TRANSLATIONS, tDynamic as tDynamicHelper } from "@/data/translations";

interface LanguageContextType {
  language: Language;
  setLanguage: (lang: Language) => void;
  t: TranslationDictionary;
  tDynamic: (text: string | null | undefined) => string;
}

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);
const RTL_LANGUAGES = new Set<string>(["ur", "ks", "sd"]);

function syncDocumentLanguage(lang: Language) {
  if (typeof document === "undefined") return;
  document.documentElement.lang = lang;
  document.documentElement.dir = RTL_LANGUAGES.has(lang) ? "rtl" : "ltr";
}

export const LanguageProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  // Deterministic SSR/client initial value avoids React hydration mismatch when localStorage differs
  const [language, setLanguageState] = useState<Language>("en");

  useEffect(() => {
    const savedLang = (localStorage.getItem("vigbot_lang") || localStorage.getItem("agent65_lang")) as Language;
    if (savedLang && savedLang in TRANSLATIONS) {
      setLanguageState(savedLang);
      syncDocumentLanguage(savedLang);
    } else {
      syncDocumentLanguage("en");
    }
  }, []);

  const setLanguage = (lang: Language) => {
    setLanguageState(lang);
    if (typeof window !== "undefined") {
      localStorage.setItem("vigbot_lang", lang);
    }
    syncDocumentLanguage(lang);
  };

  const t = TRANSLATIONS[language] || TRANSLATIONS.en;
  const tDynamic = (text: string | null | undefined) => tDynamicHelper(text, language);

  return (
    <LanguageContext.Provider value={{ language, setLanguage, t, tDynamic }}>
      {children}
    </LanguageContext.Provider>
  );
};

export const useLanguage = (): LanguageContextType => {
  const context = useContext(LanguageContext);
  if (!context) {
    return {
      language: "en",
      setLanguage: () => { },
      t: TRANSLATIONS.en,
      tDynamic: (text) => tDynamicHelper(text, "en"),
    };
  }
  return context;
};
