from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone
from loans.models import TimeDeposit

class Command(BaseCommand):
    help = "Update all active time deposits and compute interest automatically."

    def handle(self, *args, **options):
        deposits = TimeDeposit.objects.filter(status="active")
        if not deposits.exists():
            self.stdout.write(self.style.WARNING("No active time deposits found."))
            return

        for deposit in deposits:
            # Compute how many complete 3-month periods have passed
            today = timezone.now().date()
            months_passed = (today.year - deposit.start_date.year) * 12 + (today.month - deposit.start_date.month)
            periods_elapsed = months_passed // 3

            if periods_elapsed > 0:
                # Compute interest for each 3-month period
                monthly_interest = (deposit.deposit_amount * (deposit.annual_interest_rate / Decimal(100))) / 12
                interest_earned = monthly_interest * 3 * periods_elapsed

                # Update fields
                deposit.total_interest_earned = interest_earned
                deposit.current_balance = deposit.deposit_amount + interest_earned
                deposit.save(update_fields=["total_interest_earned", "current_balance"])

                self.stdout.write(
                    self.style.SUCCESS(
                        f"Updated {deposit.name}: total interest = {deposit.total_interest_earned}, "
                        f"current balance = {deposit.current_balance}"
                    )
                )
            else:
                self.stdout.write(f"No 3-month period elapsed for {deposit.name}. Skipping.")
