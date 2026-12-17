import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { Session } from "@supabase/supabase-js";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { money } from "./demo";
import { businessRequest } from "./lib/business";

export type BillingPlanItem = {
  code: "founder_monthly" | "monthly" | "annual_card" | "annual_pix";
  name: string;
  amount_cents: number;
  installment_cents: number | null;
  installments: number;
  cycle_label: string;
  payment_url: string | null;
};

export type BillingStatus = {
  subscription_status: "trial" | "active" | "past_due" | "canceled";
  plan_code: string;
  has_access: boolean;
  isenta_trial: boolean;
  assinatura_ativa: boolean;
  is_exempt: boolean;
  is_founder: boolean;
  trial_inicio: string | null;
  trial_fim: string | null;
  days_left: number;
  trial_banner: string | null;
  current_period_end: string | null;
  monthly_price_cents: number;
  regular_monthly_price_cents: number;
  founder_price_cents: number;
  annual_card_cents: number;
  annual_card_installment_cents: number;
  annual_pix_cents: number;
  asaas_configured: boolean;
  last_invoice_url: string | null;
  plans: BillingPlanItem[];
};

export default function BillingPanel({ session }: { session: Session }) {
  const token = useRef(session.access_token);
  token.current = session.access_token;

  const [billing, setBilling] = useState<BillingStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [plan, setPlan] = useState<BillingPlanItem["code"]>("monthly");
  const [cpfCnpj, setCpfCnpj] = useState("");
  const [invoiceUrl, setInvoiceUrl] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError("");
    try {
      const data = await businessRequest<BillingStatus>(
        "/me/billing",
        token.current,
        undefined,
        "GET",
        signal,
      );
      if (!signal?.aborted) {
        setBilling(data);
        setInvoiceUrl(data.last_invoice_url);
        if (data.is_founder) setPlan("founder_monthly");
      }
    } catch (e) {
      if (!signal?.aborted) setError((e as Error).message);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const c = new AbortController();
    void load(c.signal);
    return () => c.abort();
  }, [load, session.user.id]);

  async function subscribe(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await businessRequest<{
        invoice_url: string | null;
        amount_cents: number;
      }>("/me/billing/subscribe", token.current, {
        plan,
        billing_type: plan === "annual_pix" ? "PIX" : "CREDIT_CARD",
        cpf_cnpj: cpfCnpj.replace(/\D/g, ""),
      });
      setInvoiceUrl(result.invoice_url);
      setMessage(
        "Cobrança gerada no Asaas! Conclua o pagamento no link abaixo e depois clique em 'Já paguei, verificar agora'.",
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function syncNow() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const data = await businessRequest<BillingStatus>(
        "/me/billing/sync",
        token.current,
        {},
        "POST",
      );
      setBilling(data);
      setInvoiceUrl(data.last_invoice_url);
      setMessage(
        data.assinatura_ativa
          ? "Pagamento confirmado! Sua assinatura está ativa."
          : "Pagamento ainda não confirmado pelo Asaas.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <p role="status">Carregando seu plano…</p>;
  if (!billing) {
    return (
      <section>
        <h1>Plano e assinatura</h1>
        <p role="alert">
          {error || "Complete seu perfil em Meu espaço para iniciar seus 14 dias grátis."}
        </p>
      </section>
    );
  }

  return (
    <section>
      <div className="page-heading">
        <div>
          <p className="eyebrow">ASSINATURA LEVIA AGENDA</p>
          <h1>{billing.has_access ? "Plano e teste grátis" : "Reative sua conta"}</h1>
        </div>
      </div>

      <Card>
        <CardContent>
          <h2>Status atual</h2>
          {billing.is_exempt ? (
            <p>
              <strong>Acesso liberado</strong> (conta isenta de bloqueio por teste).
            </p>
          ) : billing.assinatura_ativa ? (
            <p>
              <strong>Assinatura ativa</strong> ({billing.plan_code})
              {billing.current_period_end
                ? ` · Válida até ${new Date(billing.current_period_end).toLocaleDateString("pt-BR")}`
                : ""}
            </p>
          ) : billing.has_access && billing.trial_banner ? (
            <p>
              <strong>{billing.trial_banner}</strong> (sem cartão durante os 14 dias).
            </p>
          ) : (
            <p role="alert">
              <strong>Seu período de teste de 14 dias terminou.</strong> Seus serviços,
              clientes e agendamentos continuam salvos. Escolha um plano abaixo para
              reativar seu painel e seu link público.
            </p>
          )}
        </CardContent>
      </Card>

      <div className="service-grid">
        {billing.plans.map((item) => (
          <Card key={item.code}>
            <CardContent>
              <h2>{item.name}</h2>
              <p>
                <strong>
                  {item.installments > 1 && item.installment_cents
                    ? `${item.installments}x de ${money(item.installment_cents / 100)}`
                    : money(item.amount_cents / 100)}
                </strong>
              </p>
              <p className="muted">{item.cycle_label}</p>
              <div className="actions">
                {item.payment_url ? (
                  <Button asChild>
                    <a href={item.payment_url} target="_blank" rel="noreferrer">
                      Pagar no Asaas
                    </a>
                  </Button>
                ) : (
                  <Button
                    type="button"
                    variant={plan === item.code ? "default" : "outline"}
                    onClick={() => setPlan(item.code)}
                  >
                    {plan === item.code ? "Selecionado" : "Selecionar"}
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardContent>
          <h2>Pagamento via Asaas</h2>
          {!billing.asaas_configured && !billing.plans.some((p) => p.payment_url) && (
            <p className="muted">
              Aguardando configuração dos links externos ou da chave API do Asaas no
              servidor.
            </p>
          )}
          {billing.asaas_configured && (
            <form onSubmit={subscribe}>
              <fieldset disabled={busy}>
                <label className="field">
                  CPF ou CNPJ (exigido pelo Asaas)
                  <Input
                    required
                    minLength={11}
                    maxLength={18}
                    placeholder="Somente números ou formatado"
                    value={cpfCnpj}
                    onChange={(e) => setCpfCnpj(e.target.value)}
                  />
                </label>
                <div className="actions">
                  <Button type="submit">
                    {busy ? "Gerando cobrança…" : "Gerar pagamento no Asaas"}
                  </Button>
                  {invoiceUrl && (
                    <Button asChild type="button" variant="outline">
                      <a href={invoiceUrl} target="_blank" rel="noreferrer">
                        Abrir pagamento no Asaas
                      </a>
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="outline"
                    disabled={busy}
                    onClick={() => void syncNow()}
                  >
                    Já paguei, verificar agora
                  </Button>
                </div>
              </fieldset>
            </form>
          )}
          {message && <p role="status">{message}</p>}
          {error && (
            <p role="alert" className="upload-error">
              {error}
            </p>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
