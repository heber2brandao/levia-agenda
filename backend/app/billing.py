from __future__ import annotations

import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Professional
from app.profiles import TenantSession, User

router = APIRouter(prefix="/api/v1/me/billing", tags=["assinatura"])
webhook_router = APIRouter(prefix="/api/v1/billing", tags=["assinatura"])


class SubscribeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Literal["founder_monthly", "monthly", "annual_card", "annual_pix"]
    billing_type: Literal["PIX", "CREDIT_CARD", "BOLETO"] | None = None
    cpf_cnpj: str = Field(min_length=11, max_length=20)

    @field_validator("cpf_cnpj")
    @classmethod
    def valid_cpf_cnpj(cls, value: str) -> str:
        digits = re.sub(r"\D", "", value)
        if len(digits) not in (11, 14):
            raise ValueError("Informe um CPF (11 dígitos) ou CNPJ (14 dígitos) válido")
        return digits


def _own_professional(user: UUID, session: Session, lock: bool = False) -> Professional:
    query = select(Professional).where(Professional.owner_id == user)
    if lock:
        query = query.with_for_update()
    professional = session.scalar(query)
    if professional is None:
        raise HTTPException(404, "Complete seu perfil primeiro")
    return professional


def asaas_base_url(settings: Settings) -> str:
    return "https://api-sandbox.asaas.com/v3" if settings.asaas_sandbox else "https://api.asaas.com/v3"


def is_founder_account(tenant: Professional, settings: Settings) -> bool:
    if tenant.is_founder or tenant.isenta_trial:
        return True
    return bool(
        tenant.email and tenant.email.lower() in {e.lower() for e in settings.founder_emails}
    )


def effective_monthly_cents(tenant: Professional, settings: Settings) -> int:
    if is_founder_account(tenant, settings):
        return settings.founder_price_cents
    if tenant.locked_monthly_cents is not None:
        return tenant.locked_monthly_cents
    return settings.monthly_price_cents


def has_active_access(
    tenant: Professional, settings: Settings, now: datetime | None = None
) -> bool:
    now = now or datetime.now(UTC)
    if tenant.owner_id in settings.billing_exempt_owner_ids:
        return True
    if tenant.isenta_trial:
        return True
    if tenant.assinatura_ativa:
        return True
    if tenant.subscription_status == "active":
        return tenant.current_period_end is None or tenant.current_period_end > now
    return bool(tenant.trial_fim and now <= tenant.trial_fim)


def require_active_access(
    tenant: Professional,
    settings: Settings,
    detail: str = "Seu período de teste de 14 dias terminou. Escolha um plano para continuar.",
) -> None:
    if not has_active_access(tenant, settings):
        raise HTTPException(402, detail)


def compute_trial_banner(
    tenant: Professional, now: datetime | None = None
) -> tuple[int, str | None]:
    now = now or datetime.now(UTC)
    if tenant.assinatura_ativa or tenant.isenta_trial or not tenant.trial_fim:
        return 0, None
    if now > tenant.trial_fim:
        return 0, None
    try:
        zone = ZoneInfo(tenant.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = UTC
    days_left = (tenant.trial_fim.astimezone(zone).date() - now.astimezone(zone).date()).days
    days_left = max(0, days_left)
    if days_left == 7:
        return 7, "Seu teste termina em 7 dias."
    if days_left == 3:
        return 3, "Seu teste termina em 3 dias."
    if days_left <= 1 and (days_left == 0 or (tenant.trial_fim - now) <= timedelta(hours=24)):
        return days_left, "Hoje é o último dia do seu teste."
    return days_left, f"Período de teste: restam {days_left} dias."


def billing_plans_catalog(tenant: Professional, settings: Settings) -> list[dict]:
    plans = [
        {
            "code": "monthly",
            "name": "Mensal lançamento",
            "amount_cents": settings.monthly_price_cents,
            "installment_cents": None,
            "installments": 1,
            "cycle_label": "R$ 29,90/mês · recorrente no cartão (preço travado, sem adesão)",
            "payment_url": settings.asaas_link_monthly or None,
        },
        {
            "code": "annual_card",
            "name": "Anual no cartão",
            "amount_cents": settings.annual_card_cents,
            "installment_cents": settings.annual_card_cents // 12,
            "installments": 12,
            "cycle_label": "12x de R$ 24,90 (R$ 298,80/ano)",
            "payment_url": settings.asaas_link_annual_card or None,
        },
        {
            "code": "annual_pix",
            "name": "Anual no Pix",
            "amount_cents": settings.annual_pix_cents,
            "installment_cents": None,
            "installments": 1,
            "cycle_label": "R$ 269,00 à vista no Pix",
            "payment_url": settings.asaas_link_annual_pix or None,
        },
    ]
    if is_founder_account(tenant, settings):
        plans.insert(
            0,
            {
                "code": "founder_monthly",
                "name": "Fundadoras (vitalício)",
                "amount_cents": settings.founder_price_cents,
                "installment_cents": None,
                "installments": 1,
                "cycle_label": "R$ 19,90/mês vitalício · exclusivo das 5 testadoras",
                "payment_url": settings.asaas_link_founder or None,
            },
        )
    return plans


def billing_status_payload(
    tenant: Professional, settings: Settings, now: datetime | None = None
) -> dict:
    now = now or datetime.now(UTC)
    founder = is_founder_account(tenant, settings)
    days_left, trial_banner = compute_trial_banner(tenant, now)
    active = has_active_access(tenant, settings, now)
    return {
        "subscription_status": "active" if tenant.assinatura_ativa else tenant.subscription_status,
        "plan_code": "founder_monthly" if founder and tenant.plan_code == "monthly" else tenant.plan_code,
        "has_access": active,
        "isenta_trial": tenant.isenta_trial,
        "assinatura_ativa": tenant.assinatura_ativa,
        "is_exempt": tenant.owner_id in settings.billing_exempt_owner_ids or tenant.isenta_trial,
        "is_founder": founder,
        "trial_inicio": tenant.trial_inicio,
        "trial_fim": tenant.trial_fim,
        "days_left": days_left,
        "trial_banner": trial_banner,
        "current_period_end": tenant.current_period_end,
        "monthly_price_cents": effective_monthly_cents(tenant, settings),
        "regular_monthly_price_cents": settings.monthly_price_cents,
        "founder_price_cents": settings.founder_price_cents,
        "annual_card_cents": settings.annual_card_cents,
        "annual_card_installment_cents": settings.annual_card_cents // 12,
        "annual_pix_cents": settings.annual_pix_cents,
        "asaas_configured": bool(settings.asaas_api_key),
        "last_invoice_url": tenant.last_invoice_url,
        "plans": billing_plans_catalog(tenant, settings),
    }


def _asaas_request(
    settings: Settings,
    method: str,
    path: str,
    payload: dict | None = None,
) -> dict:
    if not settings.asaas_api_key:
        raise HTTPException(
            503,
            "Falta configurar a credencial LEVIA_ASAAS_API_KEY ou os links de pagamento do Asaas.",
        )
    headers = {
        "access_token": settings.asaas_api_key.get_secret_value(),
        "Content-Type": "application/json",
    }
    try:
        response = httpx.request(
            method,
            asaas_base_url(settings) + path,
            headers=headers,
            json=payload,
            timeout=10.0,
        )
    except httpx.HTTPError:
        raise HTTPException(502, "Não foi possível comunicar com o Asaas. Tente novamente.") from None
    if response.status_code >= 400:
        raise HTTPException(502, "O Asaas recusou os dados informados. Confira CPF/CNPJ e e-mail.")
    return response.json()


def _ensure_customer(settings: Settings, tenant: Professional, cpf_cnpj: str) -> str:
    if tenant.asaas_customer_id:
        return tenant.asaas_customer_id
    payload = {
        "name": tenant.name,
        "cpfCnpj": cpf_cnpj,
        "mobilePhone": re.sub(r"\D", "", tenant.phone),
        "externalReference": str(tenant.id),
    }
    if tenant.email:
        payload["email"] = tenant.email
    customer = _asaas_request(settings, "POST", "/customers", payload)
    tenant.asaas_customer_id = customer["id"]
    return customer["id"]


def _activate_tenant(tenant: Professional, plan_code: str | None, now: datetime) -> None:
    resolved_plan = plan_code or tenant.plan_code
    days = 365 if resolved_plan in ("annual_card", "annual_pix") else 32
    base = (
        tenant.current_period_end
        if tenant.current_period_end and tenant.current_period_end > now
        else now
    )
    tenant.assinatura_ativa = True
    tenant.subscription_status = "active"
    tenant.current_period_end = base + timedelta(days=days)


@router.get("")
def get_billing(user: User, session: TenantSession, request: Request):
    tenant = _own_professional(user, session)
    return billing_status_payload(tenant, request.app.state.settings)


@router.post("/subscribe")
def subscribe(data: SubscribeInput, user: User, session: TenantSession, request: Request):
    settings: Settings = request.app.state.settings
    tenant = _own_professional(user, session, lock=True)
    if data.plan == "founder_monthly" and not is_founder_account(tenant, settings):
        raise HTTPException(403, "Plano exclusivo para as 5 testadoras fundadoras.")
    if is_founder_account(tenant, settings) and not tenant.is_founder:
        tenant.is_founder = True
    customer_id = _ensure_customer(settings, tenant, data.cpf_cnpj)
    today_str = datetime.now(UTC).date().isoformat()

    if data.plan in ("founder_monthly", "monthly"):
        amount_cents = (
            settings.founder_price_cents
            if data.plan == "founder_monthly"
            else settings.monthly_price_cents
        )
        sub = _asaas_request(
            settings,
            "POST",
            "/subscriptions",
            {
                "customer": customer_id,
                "billingType": data.billing_type or "CREDIT_CARD",
                "value": round(amount_cents / 100, 2),
                "nextDueDate": today_str,
                "cycle": "MONTHLY",
                "description": (
                    "Levia Agenda - Plano Fundadora"
                    if data.plan == "founder_monthly"
                    else "Levia Agenda - Mensal Lançamento"
                ),
                "externalReference": f"levia:{tenant.id}:{data.plan}",
            },
        )
        payments = _asaas_request(settings, "GET", f"/subscriptions/{sub['id']}/payments")
        first = (payments.get("data") or [{}])[0]
        tenant.asaas_subscription_id = sub["id"]
        tenant.asaas_payment_id = first.get("id")
        tenant.last_invoice_url = first.get("invoiceUrl")
        tenant.plan_code = data.plan
        tenant.locked_monthly_cents = amount_cents
        session.flush()
        return {
            "invoice_url": tenant.last_invoice_url,
            "payment_id": tenant.asaas_payment_id,
            "subscription_id": tenant.asaas_subscription_id,
            "amount_cents": amount_cents,
        }

    if data.plan == "annual_card":
        amount_cents = settings.annual_card_cents
        payment = _asaas_request(
            settings,
            "POST",
            "/payments",
            {
                "customer": customer_id,
                "billingType": "CREDIT_CARD",
                "value": round(amount_cents / 100, 2),
                "installmentCount": 12,
                "installmentValue": round((amount_cents / 12) / 100, 2),
                "dueDate": today_str,
                "description": "Levia Agenda - Plano Anual (12x Cartão)",
                "externalReference": f"levia:{tenant.id}:annual_card",
            },
        )
    else:
        amount_cents = settings.annual_pix_cents
        payment = _asaas_request(
            settings,
            "POST",
            "/payments",
            {
                "customer": customer_id,
                "billingType": "PIX",
                "value": round(amount_cents / 100, 2),
                "dueDate": today_str,
                "description": "Levia Agenda - Plano Anual (Pix à vista)",
                "externalReference": f"levia:{tenant.id}:annual_pix",
            },
        )

    tenant.asaas_payment_id = payment["id"]
    tenant.last_invoice_url = payment.get("invoiceUrl")
    tenant.plan_code = data.plan
    session.flush()
    return {
        "invoice_url": tenant.last_invoice_url,
        "payment_id": tenant.asaas_payment_id,
        "subscription_id": None,
        "amount_cents": amount_cents,
    }


@router.post("/sync")
def sync_billing(user: User, session: TenantSession, request: Request):
    settings: Settings = request.app.state.settings
    tenant = _own_professional(user, session, lock=True)
    if not tenant.asaas_payment_id and not tenant.asaas_subscription_id:
        return billing_status_payload(tenant, settings)
    payment_id = tenant.asaas_payment_id
    if not payment_id and tenant.asaas_subscription_id:
        payments = _asaas_request(
            settings, "GET", f"/subscriptions/{tenant.asaas_subscription_id}/payments"
        )
        first = (payments.get("data") or [{}])[0]
        payment_id = first.get("id")
        if payment_id:
            tenant.asaas_payment_id = payment_id
            tenant.last_invoice_url = first.get("invoiceUrl") or tenant.last_invoice_url
    if payment_id:
        payment = _asaas_request(settings, "GET", f"/payments/{payment_id}")
        if payment.get("status") in ("CONFIRMED", "RECEIVED"):
            _activate_tenant(tenant, tenant.plan_code, datetime.now(UTC))
    session.flush()
    return billing_status_payload(tenant, settings)


@webhook_router.api_route("/asaas", methods=["GET", "HEAD"])
@webhook_router.api_route("/webhook", methods=["GET", "HEAD"])
def asaas_webhook_probe():
    return {"ok": True}


@webhook_router.post("/asaas")
@webhook_router.post("/webhook")
async def asaas_webhook(request: Request):
    settings: Settings = request.app.state.settings
    if not settings.asaas_webhook_token:
        raise HTTPException(503, "Webhook não configurado")
    received = request.headers.get("asaas-access-token", "")
    if not hmac.compare_digest(received, settings.asaas_webhook_token.get_secret_value()):
        raise HTTPException(401, "Token inválido")
    if request.app.state.engine is None:
        raise HTTPException(503, "Banco indisponível")

    payload = await request.json()
    event = payload.get("event", "")
    payment = payload.get("payment") or {}
    pay_id = payment.get("id") or ""
    sub_id = payment.get("subscription") or ""
    ext_ref = payment.get("externalReference") or ""
    tenant_ref = ""
    plan_from_ref = None
    if isinstance(ext_ref, str) and ext_ref.startswith("levia:"):
        parts = ext_ref.split(":")
        if len(parts) >= 2:
            try:
                tenant_ref = str(UUID(parts[1]))
            except ValueError:
                tenant_ref = ""
        if len(parts) >= 3:
            plan_from_ref = parts[2]

    with Session(request.app.state.engine) as session, session.begin():
        session.execute(
            text(
                "SELECT set_config('levia.billing_tenant', :t, true), "
                "set_config('levia.billing_sub_id', :s, true), "
                "set_config('levia.billing_pay_id', :p, true)"
            ),
            {"t": tenant_ref, "s": sub_id, "p": pay_id},
        )
        tenant = session.scalar(
            select(Professional).where(
                (Professional.id == UUID(tenant_ref))
                if tenant_ref
                else (
                    (Professional.asaas_subscription_id == sub_id)
                    if sub_id
                    else (Professional.asaas_payment_id == pay_id)
                )
            )
        )
        session.execute(
            text(
                "SELECT set_config('levia.billing_tenant', '', true), "
                "set_config('levia.billing_sub_id', '', true), "
                "set_config('levia.billing_pay_id', '', true)"
            )
        )
        if not tenant:
            return {"ok": True, "ignored": True}

        session.execute(
            text("SELECT set_config('levia.user_id', :id, true)"), {"id": str(tenant.owner_id)}
        )
        if event in ("PAYMENT_CONFIRMED", "PAYMENT_RECEIVED"):
            if plan_from_ref in ("founder_monthly", "monthly", "annual_card", "annual_pix"):
                tenant.plan_code = plan_from_ref
            if pay_id:
                tenant.asaas_payment_id = pay_id
            _activate_tenant(tenant, plan_from_ref, datetime.now(UTC))
        elif event == "PAYMENT_OVERDUE":
            tenant.assinatura_ativa = False
            tenant.subscription_status = "past_due"
        elif event == "SUBSCRIPTION_DELETED":
            tenant.assinatura_ativa = False
            tenant.subscription_status = "canceled"
        session.flush()
    return {"ok": True}
