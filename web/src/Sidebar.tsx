import { useI18n } from "./i18n";
import {
  Layers,
  ChevronRight,
  Settings,
  Sun,
  Circle,
  MessageSquare,
  Plug,
} from "lucide-react";
export type Section = "prompts" | "chat" | "mcps" | "preferences";
type Props = {
  section: Section;
  base: string;
  navigate: (section: Section) => void;
  toggleTheme: () => void;
};
export function Sidebar({ section, base, navigate, toggleTheme }: Props) {
  const { t } = useI18n();
  return (
    <aside className="sidebar">
      <a
        className="brand"
        href="#"
        onClick={(e) => {
          e.preventDefault();
          navigate("prompts");
        }}
      >
        <span className="brand-icon">
          <Layers size={21} />
        </span>
        Codex Devbox<span className="badge">WEB</span>
      </a>
      <p className="nav-label">{t("nav.workspace")}</p>
      <nav aria-label={t("nav.main")}>
        <button
          className={section === "chat" ? "nav-item selected" : "nav-item"}
          aria-current={section === "chat" ? "page" : undefined}
          onClick={() => navigate("chat")}
        >
          <MessageSquare size={18} />
          {t("nav.chat")}
          <ChevronRight size={15} />
        </button>
        <button
          className={section === "prompts" ? "nav-item selected" : "nav-item"}
          onClick={() => navigate("prompts")}
        >
          <Layers size={18} />
          {t("nav.prompts")}
          <ChevronRight size={15} />
        </button>
        <button
          className={section === "mcps" ? "nav-item selected" : "nav-item"}
          aria-current={section === "mcps" ? "page" : undefined}
          onClick={() => navigate("mcps")}
        >
          <Plug size={18} />
          {t("nav.mcps")}
          <ChevronRight size={15} />
        </button>
      </nav>
      <nav className="sidebar-settings" aria-label={t("nav.settings")}>
        <button
          className={
            section === "preferences" ? "nav-item selected" : "nav-item"
          }
          onClick={() => navigate("preferences")}
        >
          <Settings size={18} />
          {t("nav.preferences")}
        </button>
      </nav>
      <div className="sidebar-bottom">
        <span className="connection">
          <Circle size={8} fill="currentColor" />
          {t("nav.endpoint")}
        </span>
        <span className="endpoint" title={base}>
          {base || t("nav.noConnection")}
        </span>
        <div className="sidebar-footer">
          <span>{t("nav.tagline")}</span>
          <button aria-label={t("nav.theme")} onClick={toggleTheme}>
            <Sun size={16} />
          </button>
        </div>
      </div>
    </aside>
  );
}
