from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.billing import (
    SubscribeInput,
    billing_plans_catalog,
    billing_status_payload,
    compute_trial_banner,
    has_active_access,
    require_active_access,
)
from app.core.config import Settings
from app.models import Professional


def _make_prof(**kwargs) -> Professional:
    inicio = kwargs.pop("trial_inicio", datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    fim = kwargs.pop("trial_fim", inicio + timedelta(days=14))
    defaults = {
        "id": uuid4(),
        "owner_id": uuid4(),
        "name": "Ana",
        "studio_name": "Studio Ana",
        "phone": "65999999999",
        "email": "ana@example.com",
        "specialties": ["Unhas"],
        "timezone": "America/Cuiaba",
        "subscription_status": "trial",
        "plan_code": "trial",
        "is_founder": False,
        "isenta_trial": False,
        "assinatura_ativa": False,
        "trial_inicio": inicio,
        "trial_fim": fim,
    }
    defaults.update(kwargs)
    return Professional(**defaults)


def test_new_account_trial_fim_is_14_days_after_trial_inicio():
    inicio = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    prof = _make_prof(trial_inicio=inicio, trial_fim=inicio + timedelta(days=14))
    assert prof.trial_fim - prof.trial_inicio == timedelta(days=14)
    assert prof.isenta_trial is False
    assert prof.assinatura_ativa is False


def test_trial_banners_at_7_3_and_1_day_left():
    inicio = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    prof = _make_prof(trial_inicio=inicio, trial_fim=inicio + timedelta(days=14))

    days_7, msg_7 = compute_trial_banner(prof, inicio + timedelta(days=7))
    assert days_7 == 7
    assert msg_7 == "Seu teste termina em 7 dias."

    days_3, msg_3 = compute_trial_banner(prof, inicio + timedelta(days=11))
    assert days_3 == 3
    assert msg_3 == "Seu teste termina em 3 dias."

    days_1, msg_1 = compute_trial_banner(prof, inicio + timedelta(days=13, hours=12))
    assert days_1 <= 1
    assert msg_1 == "Hoje é o último dia do seu teste."


def test_day_15_blocks_panel_and_public_booking():
    settings = Settings()
    inicio = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    prof = _make_prof(trial_inicio=inicio, trial_fim=inicio + timedelta(days=14))
    day_15 = inicio + timedelta(days=14, seconds=1)

    assert not has_active_access(prof, settings, day_15)
    payload = billing_status_payload(prof, settings, day_15)
    assert payload["has_access"] is False

    # Simulate blocking both panel mutations and public booking endpoints
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.billing.has_active_access", lambda t, s: has_active_access(t, s, day_15))
        with pytest.raises(HTTPException) as exc:
            require_active_access(prof, settings, "Agendamentos temporariamente indisponíveis para este espaço.")
        assert exc.value.status_code == 402
        assert "indisponíveis" in exc.value.detail


def test_isenta_trial_never_blocks_on_day_15():
    settings = Settings()
    inicio = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    founder = _make_prof(
        trial_inicio=inicio,
        trial_fim=inicio + timedelta(days=14),
        isenta_trial=True,
    )
    day_15 = inicio + timedelta(days=20)
    assert has_active_access(founder, settings, day_15)
    assert billing_status_payload(founder, settings, day_15)["has_access"] is True


def test_reactivating_assinatura_ativa_restores_access():
    settings = Settings()
    inicio = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    prof = _make_prof(trial_inicio=inicio, trial_fim=inicio + timedelta(days=14))
    day_15 = inicio + timedelta(days=15)

    assert not has_active_access(prof, settings, day_15)
    prof.assinatura_ativa = True
    assert has_active_access(prof, settings, day_15)
    assert billing_status_payload(prof, settings, day_15)["has_access"] is True


def test_four_payment_plans_have_exact_values_and_urls():
    settings = Settings(
        asaas_link_monthly="https://www.asaas.com/c/mensal-2990",
        asaas_link_annual_card="https://www.asaas.com/c/anual-cartao",
        asaas_link_annual_pix="https://www.asaas.com/c/anual-pix",
        asaas_link_founder="https://www.asaas.com/c/fundadora-1990",
    )
    regular = _make_prof(is_founder=False, isenta_trial=False)
    regular_plans = {p["code"]: p for p in billing_plans_catalog(regular, settings)}
    assert set(regular_plans.keys()) == {"monthly", "annual_card", "annual_pix"}
    assert regular_plans["monthly"]["amount_cents"] == 2990
    assert regular_plans["monthly"]["payment_url"] == "https://www.asaas.com/c/mensal-2990"
    assert regular_plans["annual_card"]["amount_cents"] == 29880
    assert regular_plans["annual_card"]["installment_cents"] == 2490
    assert regular_plans["annual_card"]["installments"] == 12
    assert regular_plans["annual_card"]["payment_url"] == "https://www.asaas.com/c/anual-cartao"
    assert regular_plans["annual_pix"]["amount_cents"] == 26900
    assert regular_plans["annual_pix"]["payment_url"] == "https://www.asaas.com/c/anual-pix"

    founder = _make_prof(is_founder=True)
    founder_plans = {p["code"]: p for p in billing_plans_catalog(founder, settings)}
    assert "founder_monthly" in founder_plans
    assert founder_plans["founder_monthly"]["amount_cents"] == 1990
    assert founder_plans["founder_monthly"]["payment_url"] == "https://www.asaas.com/c/fundadora-1990"
    assert founder_plans["monthly"]["amount_cents"] == 2990


def test_subscribe_input_cpf_cnpj_validation():
    assert SubscribeInput(plan="monthly", cpf_cnpj="123.456.789-01").cpf_cnpj == "12345678901"
    with pytest.raises(ValidationError):
        SubscribeInput(plan="annual_card", cpf_cnpj="12345")
