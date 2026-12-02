"""Persistent, atomic application allowance for optional paid agent calls."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from uuid import uuid4

from contribmatch.database import connect

MAX_MODEL_CALLS = 4
MAX_INPUT_TOKENS = 12000
MAX_OUTPUT_TOKENS = 1024
MICRO = Decimal(1_000_000)


class BudgetUnavailable(Exception):
    """Pricing or allowance is absent; the provider must not be called."""


class BudgetExhausted(Exception):
    """A persistent allowance would be exceeded by the next reservation."""


def micros(usd: Decimal) -> int:
    return int((usd * MICRO).to_integral_value(rounding=ROUND_CEILING))


@dataclass(frozen=True)
class Reservation:
    id: str
    maximum: int
    provider: str
    model: str
    input_rate: Decimal
    output_rate: Decimal


class BudgetLedger:
    def __init__(self, path):
        self.path = path

    def reserve(self, *, provider, model, input_rate, output_rate, daily_usd, total_usd,
                daily_requests, total_requests):
        rates = (input_rate, output_rate)
        if not provider or not model or any(x <= 0 for x in rates) or daily_usd <= 0 or total_usd <= 0:
            raise BudgetUnavailable('Configure positive provider rates and daily/total agent allowances')
        if daily_requests <= 0 or total_requests <= 0:
            raise BudgetUnavailable('Configure positive request quotas')
        maximum = micros(MAX_MODEL_CALLS * (
            Decimal(MAX_INPUT_TOKENS) * input_rate + Decimal(MAX_OUTPUT_TOKENS) * output_rate
        ) / MICRO)
        if maximum <= 0:
            raise BudgetUnavailable('Provider pricing rounds to zero')
        now = datetime.now(timezone.utc)
        day = now.date().isoformat()
        stamp = now.isoformat()
        reservation = Reservation(str(uuid4()), maximum, provider, model, input_rate, output_rate)
        db = connect(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            daily = db.execute('SELECT COALESCE(SUM(charged_micro_usd),0),COUNT(*) FROM provider_budget_ledger WHERE budget_day=?', (day,)).fetchone()
            total = db.execute('SELECT COALESCE(SUM(charged_micro_usd),0),COUNT(*) FROM provider_budget_ledger').fetchone()
            if (daily[0] + maximum > micros(daily_usd) or total[0] + maximum > micros(total_usd)
                    or daily[1] >= daily_requests or total[1] >= total_requests):
                raise BudgetExhausted('Agent allowance exhausted')
            db.execute('''INSERT INTO provider_budget_ledger
                (id,budget_day,provider,model,reserved_micro_usd,charged_micro_usd,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,'reserved',?,?)''',
                (reservation.id,day,provider,model,maximum,maximum,stamp,stamp))
            db.commit()
            return reservation
        finally:
            db.close()

    def settle(self, reservation: Reservation, *, complete: bool, input_tokens=None, output_tokens=None):
        # Only a fully successful run with usage for every model call may refund.
        valid = (complete and isinstance(input_tokens,int) and isinstance(output_tokens,int)
                 and 0 < input_tokens <= MAX_MODEL_CALLS * MAX_INPUT_TOKENS
                 and 0 <= output_tokens <= MAX_MODEL_CALLS * MAX_OUTPUT_TOKENS)
        charge = min(reservation.maximum, micros((
            Decimal(input_tokens) * reservation.input_rate +
            Decimal(output_tokens) * reservation.output_rate) / MICRO)) if valid else reservation.maximum
        db = connect(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            db.execute('''UPDATE provider_budget_ledger SET charged_micro_usd=?,status=?,
                input_tokens=?,output_tokens=?,updated_at=? WHERE id=? AND status='reserved' ''',
                (charge,'reconciled' if valid else 'conservative',
                 input_tokens if valid else None,output_tokens if valid else None,
                 datetime.now(timezone.utc).isoformat(),reservation.id))
            db.commit()
        finally:
            db.close()
