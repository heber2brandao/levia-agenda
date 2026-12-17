import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import type { Session } from "@supabase/supabase-js";
import {
  CalendarDays,
  LayoutDashboard,
  Sparkles,
  Users,
  Settings,
  Leaf,
  Wallet,
  CreditCard,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { profileRequest, type AccountProfile } from "./lib/api";
import { businessRequest } from "./lib/business";
import type { BillingStatus } from "./BillingPanel";
import BillingPanel from "./BillingPanel";
import { supabase } from "./lib/supabase";
import { StudioLogo } from "./components/AppearanceEditor";

const navigation = [
  { path: "/conta", label: "Visão geral", icon: LayoutDashboard },
  { path: "/conta/agenda", label: "Agenda", icon: CalendarDays },
  { path: "/conta/servicos", label: "Serviços", icon: Sparkles },
  { path: "/conta/clientes", label: "Clientes", icon: Users },
  { path: "/conta/faturamento", label: "Faturamento", icon: Wallet },
  { path: "/conta/perfil", label: "Meu espaço", icon: Settings },
  { path: "/conta/plano", label: "Plano", icon: CreditCard },
];
export default function ProfessionalShell({
  session,
  children,
}: {
  session: Session;
  children: ReactNode;
}) {
  const [profile, setProfile] = useState<AccountProfile | null>(null),
    [billing, setBilling] = useState<BillingStatus | null>(null),
    [error, setError] = useState("");
  const token = useRef(session.access_token);
  token.current = session.access_token;
  const { pathname } = useLocation();
  useEffect(() => {
    const c = new AbortController();
    profileRequest(token.current, c.signal)
      .then((p) => {
        if (!c.signal.aborted) setProfile(p);
      })
      .catch(() => {});
    businessRequest<BillingStatus>("/me/billing", token.current, undefined, "GET", c.signal)
      .then((b) => {
        if (!c.signal.aborted) setBilling(b);
      })
      .catch(() => {});
    return () => c.abort();
  }, [session.user.id, pathname]);
  return (
    <div className="app-shell connected-shell">
      <aside className="sidebar">
        <Link to="/conta" className="brand">
          levia<span>agenda</span>
          <i>●</i>
        </Link>
        <p className="workspace-label">SEU ESPAÇO</p>
        <nav aria-label="Navegação principal">
          {navigation.map(({ path, label, icon: Icon }) => (
            <NavLink end={path === "/conta"} to={path} key={path}>
              <Icon size={19} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <Leaf size={26} />
          <p>
            Mais tempo para cuidar.
            <br />
            Mais leveza para crescer.
          </p>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <span>{profile?.studio_name || "Seu espaço"}</span>
          <div>
            {profile && (
              <StudioLogo
                logo={profile.logo}
                studioName={profile.studio_name}
              />
            )}
            <Button
              variant="ghost"
              onClick={async () => {
                const result = await supabase!.auth.signOut();
                if (result.error)
                  setError("Não foi possível sair. Tente novamente.");
              }}
            >
              Sair
            </Button>
          </div>
        </header>
        <main id="main-content" className="main">
          {error && <p role="alert">{error}</p>}
          {billing &&
            billing.trial_banner &&
            billing.has_access &&
            pathname !== "/conta/plano" && (
              <p className="notice" role="status">
                {billing.trial_banner}{" "}
                <Link to="/conta/plano">Ver planos</Link>
              </p>
            )}
          {billing && !billing.has_access ? (
            <BillingPanel session={session} />
          ) : (
            children
          )}
        </main>
        <footer>
          Levia Agenda <span>Feita para deixar seu dia mais leve.</span>
        </footer>
      </div>
    </div>
  );
}
