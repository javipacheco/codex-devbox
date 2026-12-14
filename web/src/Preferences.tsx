import { useI18n } from "./i18n";
import { Settings, Sun, Moon } from "lucide-react";
type Props = {
  url: string;
  setUrl: (url: string) => void;
  theme: string;
  setTheme: (theme: string) => void;
  busy: boolean;
  saveConnection: () => void;
  testConnection: () => void;
};
export function Preferences({
  url,
  setUrl,
  theme,
  setTheme,
  busy,
  saveConnection,
  testConnection,
}: Props) {
  const { t, preference, setPreference } = useI18n();
  return (
    <section className="preferences">
      <div className="settings-card">
        <h2>{t("prefs.language")}</h2>
        <p className="hint">{t("prefs.languageDescription")}</p>
        <label htmlFor="language">{t("prefs.language")}</label>
        <select
          id="language"
          value={preference}
          onChange={(event) =>
            setPreference(event.target.value as "browser" | "en" | "es")
          }
        >
          <option value="browser">{t("prefs.languageBrowser")}</option>
          <option value="en">{t("prefs.languageEnglish")}</option>
          <option value="es">{t("prefs.languageSpanish")}</option>
        </select>
      </div>

      <div className="settings-card">
        <div className="card-title">
          <Settings size={20} />
          <div>
            <h2>{t("prefs.connection")}</h2>
            <p>{t("prefs.connectionDescription")}</p>
          </div>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveConnection();
          }}
        >
          <label htmlFor="api-url">{t("prefs.apiUrl")}</label>
          <input
            id="api-url"
            disabled={busy}
            type="url"
            required
            value={url}
            placeholder={t("prefs.apiPlaceholder")}
            onChange={(e) => setUrl(e.target.value)}
          />
          <p className="hint">{t("prefs.apiHelp")}</p>
          <div className="actions">
            <button type="button" disabled={busy} onClick={testConnection}>
              {t("prefs.test")}
            </button>
            <button className="primary" disabled={busy}>
              {t("prefs.save")}
            </button>
          </div>
        </form>
      </div>
      <div className="settings-card">
        <h2>{t("prefs.appearance")}</h2>
        <p className="hint">{t("prefs.appearanceDescription")}</p>
        <div className="theme-options">
          {[
            ["system", t("prefs.system")],
            ["light", t("prefs.light")],
            ["dark", t("prefs.dark")],
          ].map(([value, label]) => (
            <button
              key={value}
              className={theme === value ? "selected" : ""}
              onClick={() => setTheme(value)}
            >
              {value === "dark" ? <Moon size={18} /> : <Sun size={18} />}{" "}
              {label}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
