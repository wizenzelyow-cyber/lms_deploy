# loans/tasks.py

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
from .models import TimeDeposit

def compute_time_deposit_interest():
    """
    Automatically compute interest for all active time deposits and update their totals.
    Interest is added only if 3 months have passed since the last computation.
    """
    today = timezone.now().date()

    # Fetch all active time deposits
    deposits = TimeDeposit.objects.filter(status="active")

    for deposit in deposits:
        # Determine the last interest update date
        last_update = deposit.last_interest_date or deposit.start_date

        # Calculate months passed since last update
        months_passed = (today.year - last_update.year) * 12 + (today.month - last_update.month)

        if months_passed >= 3:
            # Compute 3 months interest
            monthly_rate = deposit.annual_interest_rate / Decimal("100") / Decimal("12")
            interest_3_months = deposit.deposit_amount * monthly_rate * 3

            # Round interest to 2 decimal places
            interest_3_months = interest_3_months.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            # Update totals
            deposit.total_interest_earned += interest_3_months
            deposit.current_balance = deposit.deposit_amount + deposit.total_interest_earned

            # Update last interest date
            deposit.last_interest_date = today

            # Save only the updated fields
            deposit.save(update_fields=["total_interest_earned", "current_balance", "last_interest_date"])
