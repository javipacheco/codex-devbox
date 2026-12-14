import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import en from "./locales/en";
import es from "./locales/es";

export type Language = "en" | "es";
export type LanguagePreference = Language | "browser";
export type MessageKey = keyof typeof en;
export type Params = Record<string, string | number>;
export type Translate = (key: MessageKey, params?: Params) => string;
export type Message = { key: MessageKey; params?: Params };

function browserLanguage(): Language {
  for (const locale of navigator.languages?.length
    ? navigator.languages
    : [navigator.language]) {
    const language = locale.toLowerCase().split(/[-_]/)[0];
    if (language === "en" || language === "es") return language;
  }
  return "en";
}
function storedPreference(): LanguagePreference {
  const stored = localStorage.getItem("devbox-language");
  return stored === "es" || stored === "en" ? stored : "browser";
}
type I18n = {
  language: Language;
  preference: LanguagePreference;
  setPreference: (preference: LanguagePreference) => void;
  t: Translate;
  number: (value: number) => string;
};
const Context = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [preference, setPreference] = useState(storedPreference);
  const [browser, setBrowser] = useState(browserLanguage);
  const language = preference === "browser" ? browser : preference;
  const messages = language === "es" ? es : en;
  const t: Translate = (key, params) => {
    const message = messages[key];
    return params
      ? message.replace(/\{(\w+)\}/g, (token, name) =>
          String(params[name] ?? token),
        )
      : message;
  };
  useEffect(() => {
    localStorage.setItem("devbox-language", preference);
  }, [preference]);
  useEffect(() => {
    const update = () => setBrowser(browserLanguage());
    window.addEventListener("languagechange", update);
    return () => window.removeEventListener("languagechange", update);
  }, []);
  useEffect(() => {
    document.documentElement.lang = language;
    document.title = messages["app.title"];
  }, [language, messages]);
  return (
    <Context.Provider
      value={{
        language,
        preference,
        setPreference,
        t,
        number: (value) => new Intl.NumberFormat(language).format(value),
      }}
    >
      {children}
    </Context.Provider>
  );
}
export function useI18n() {
  const context = useContext(Context);
  if (!context) throw new Error("I18nProvider is required");
  return context;
}
