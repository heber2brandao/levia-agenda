from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_postgres import ADMIN_URL, client_for, sample_profile
from test_postgres import database as database  # noqa: PLC0414

from app.bookings import PaymentInput
from app.schemas import ProfileInput


def test_profile_requires_pix_key_when_deposit_is_positive():
    base = sample_profile()
    with pytest.raises(ValidationError):
        ProfileInput(**base, deposit_percent=30, pix_key=None)

    valid = ProfileInput(**base, deposit_percent=30, pix_key="  ana@pix.com  ", pix_holder_name="")
    assert valid.deposit_percent == 30
    assert valid.pix_key == "ana@pix.com"
    assert valid.pix_holder_name is None


def test_payment_input_validation():
    assert PaymentInput(payment_status="deposit_paid").paid_cents is None
    with pytest.raises(ValidationError):
        PaymentInput(payment_status="invalid")


@pytest.mark.skipif(not ADMIN_URL, reason="PostgreSQL local não configurado")
def test_public_pix_deposit_and_payment_registration(database):
    day = (datetime.now(UTC) + timedelta(days=2)).date()
    profile = {
        **sample_profile(),
        "timezone": "America/Cuiaba",
        "working_periods": [{"weekday": day.weekday(), "starts_at": "09:00", "ends_at": "18:00"}],
        "deposit_percent": 30,
        "pix_key": "65999999999",
        "pix_holder_name": "Ana Silva",
    }
    with client_for(database, uuid4()) as c:
        tenant = c.put("/api/v1/me", json=profile).json()["id"]
        service = c.post(
            "/api/v1/me/services",
            json={"name": "Alongamento", "price_cents": 10000, "duration_minutes": 60},
        ).json()["id"]

        pub = c.get(f"/api/v1/public/{tenant}").json()
        assert pub["deposit_percent"] == 30
        assert "pix_key" not in pub

        starts = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=13)
        booked = c.post(
            f"/api/v1/public/{tenant}/appointments",
            json={
                "day": str(day),
                "starts_at": starts.isoformat(),
                "service_ids": [service],
                "name": "Maria",
                "phone": "65988887777",
                "request_key": str(uuid4()),
            },
        )
        assert booked.status_code == 201, booked.text
        receipt = booked.json()
        assert receipt["deposit_percent"] == 30
        assert receipt["deposit_cents"] == 3000
        assert receipt["payment_status"] == "awaiting_deposit"
        assert receipt["pix_key"] == "65999999999"
        assert receipt["pix_holder_name"] == "Ana Silva"

        paid = c.put(
            f"/api/v1/me/appointments/{receipt['id']}/payment",
            json={"payment_status": "deposit_paid"},
        )
        assert paid.status_code == 200, paid.text
        assert paid.json()["payment_status"] == "deposit_paid"
        assert paid.json()["paid_cents"] == 3000
        assert paid.json()["paid_at"] is not None
