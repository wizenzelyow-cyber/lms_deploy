from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.db import models
from django.utils import timezone
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.core.validators import MaxValueValidator
from django.dispatch import receiver
from django.db.models.signals import post_save, post_delete
from datetime import timedelta

# -----------------------------------
# Money helpers / constants
# -----------------------------------
DEC_CENTS = Decimal("0.01")
DEC_ZERO = Decimal("0.00")


def quantize_currency(value) -> Decimal:
    """Round a value to 2 decimal places safely."""
    if value is None:
        return DEC_ZERO
    try:
        return Decimal(value).quantize(DEC_CENTS, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return DEC_ZERO


# -----------------------------------
# Reference models
# -----------------------------------
class LoanType(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Borrower(models.Model):
    GENDER_CHOICES = [
        ("male", "Male"),
        ("female", "Female"),
    ]

    name = models.CharField(max_length=100)
    address = models.CharField(max_length=255)
    contact_no = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    share_capital = models.DecimalField(
        max_digits=12, decimal_places=2, default=DEC_ZERO, help_text="Member's share capital"
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


# -----------------------------------
# Loan model
# -----------------------------------
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.core.validators import MaxValueValidator
from django.db.models import Sum, Value
from django.db.models.functions import Coalesce

DEC_ZERO = Decimal("0.00")

def quantize_currency(val):
    return (val or DEC_ZERO).quantize(Decimal("0.01"))

from decimal import Decimal
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.core.validators import MaxValueValidator
from django.utils import timezone

DEC_ZERO = Decimal("0.00")

class Loan(models.Model):
    STATUS_CHOICES = [("unpaid", "Unpaid"), ("paid", "Paid")]

    voucher_no = models.CharField(max_length=50, null=True, blank=True)
    borrower = models.ForeignKey(
        "Borrower", on_delete=models.CASCADE, db_index=True, related_name="loans"
    )
    loan_type = models.ForeignKey(
        "LoanType", on_delete=models.SET_NULL, null=True, blank=True
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)

    principal_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    interest_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    service_fee_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    penalties_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    net_amount = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    total_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    remaining_balance = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    total_penalties = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)

    capital_build_up_percent = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    capital_build_up_amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    interest_rate = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MaxValueValidator(Decimal("999.9999"))],
    )
    service_fee = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MaxValueValidator(Decimal("999.9999"))],
    )
    daily_penalty_rate = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MaxValueValidator(Decimal("999.9999"))],
    )

    loan_term = models.PositiveIntegerField(null=True, blank=True)  # months
    loan_date = models.DateField(db_index=True)
    due_date = models.DateField(db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="unpaid")
    previous_loan = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-loan_date"]

    def __str__(self):
        loan_type_name = self.loan_type.name if self.loan_type else "No Type"
        return f"{self.borrower.name} - {loan_type_name}"

    # ------------------- Computed Properties -------------------
    @property
    def total_principal_paid(self):
        return self.payments.aggregate(total=Coalesce(Sum("principal_paid"), DEC_ZERO))["total"]

    @property
    def total_interest_paid(self):
        return self.payments.aggregate(total=Coalesce(Sum("interest_paid"), DEC_ZERO))["total"]

    @property
    def total_service_fee_paid(self):
        return self.payments.aggregate(total=Coalesce(Sum("service_fee_paid"), DEC_ZERO))["total"]

    @property
    def total_penalties_paid(self):
        return self.payments.aggregate(total=Coalesce(Sum("penalties"), DEC_ZERO))["total"] or DEC_ZERO

    @property
    def remaining_balance_amount(self):
        return max((self.amount or DEC_ZERO) - self.total_principal_paid, DEC_ZERO)

    @property
    def interest_amount(self):
        if self.amount and self.interest_rate:
            return quantize_currency(self.amount * (self.interest_rate / Decimal("100")))
        return DEC_ZERO

    @property
    def service_fee_amount(self):
        if self.amount and self.service_fee:
            return quantize_currency(self.amount * (self.service_fee / Decimal("100")))
        return DEC_ZERO

    @property
    def total_loan_amount(self):
        return quantize_currency(self.amount or DEC_ZERO)

    @property
    def monthly_amortization(self):
        if self.loan_term:
            return quantize_currency(self.total_loan_amount / Decimal(self.loan_term))
        return DEC_ZERO

    @property
    def is_overdue(self):
        return bool(
            self.due_date and self.due_date < timezone.now().date() and self.remaining_balance > DEC_ZERO
        )

    def calculate_penalties(self):
        if not self.due_date or not self.daily_penalty_rate:
            return DEC_ZERO
        overdue_days = max((timezone.now().date() - self.due_date).days, 0)
        penalty = Decimal(overdue_days) * self.daily_penalty_rate * self.remaining_balance_amount
        return quantize_currency(penalty) if penalty > DEC_ZERO else DEC_ZERO

    # ------------------- Save Logic -------------------
    def save(self, *args, **kwargs):
        is_new = self._state.adding

        # Set remaining_balance and net_amount for new loans
        if is_new:
            self.interest_paid = self.interest_amount
            self.service_fee_paid = self.service_fee_amount
            self.net_amount = quantize_currency(self.amount - self.interest_paid - self.service_fee_paid)
            self.remaining_balance = self.amount or DEC_ZERO

            if self.capital_build_up_percent and self.amount:
                self.capital_build_up_amount = quantize_currency(
                    self.amount * self.capital_build_up_percent / Decimal("100")
                )

        super().save(*args, **kwargs)

        # Add capital build-up to borrower's share capital for new loans
        if is_new and self.capital_build_up_amount:
            self.borrower.share_capital = quantize_currency(
                (self.borrower.share_capital or DEC_ZERO) + self.capital_build_up_amount
            )
            self.borrower.save(update_fields=["share_capital"])

# -------------------
# Payment Model
# -------------------
class Payment(models.Model):
    borrower = models.ForeignKey(Borrower, on_delete=models.CASCADE)
    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name="payments")

    amount = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO, null=True, blank=True)
    penalties = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    principal_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    interest_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    service_fee_paid = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)

    or_number = models.CharField(max_length=50)
    payment_date = models.DateField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date"]

    def __str__(self):
        return f"Payment {self.or_number} - {self.borrower.name} - ₱{self.amount or DEC_ZERO}"

    def save(self, *args, **kwargs):
        self.amount = self.amount or DEC_ZERO
        self.principal_paid = self.principal_paid or self.amount
        self.penalties = self.penalties or DEC_ZERO
        self.interest_paid = self.interest_paid or DEC_ZERO
        self.service_fee_paid = self.service_fee_paid or DEC_ZERO

        super().save(*args, **kwargs)

        if self.loan_id:
            recalc_loan_totals(self.loan)

    def delete(self, *args, **kwargs):
        loan_id = self.loan_id
        super().delete(*args, **kwargs)
        if loan_id:
            from loans.models import Loan
            try:
                loan = Loan.objects.get(pk=loan_id)
                recalc_loan_totals(loan)
            except Loan.DoesNotExist:
                pass


# -------------------
# Central Loan Recalculation
# -------------------
def recalc_loan_totals(loan):
    """Recalculate totals for a loan based on payments efficiently."""
    if not loan:
        return

    totals = loan.payments.aggregate(
        principal=Coalesce(Sum("principal_paid"), DEC_ZERO),
        interest=Coalesce(Sum("interest_paid"), DEC_ZERO),
        service_fee=Coalesce(Sum("service_fee_paid"), DEC_ZERO),
        penalties=Coalesce(Sum("penalties"), DEC_ZERO),
    )

    loan.principal_paid = totals["principal"]
    loan.interest_paid = totals["interest"]
    loan.service_fee_paid = totals["service_fee"]
    loan.penalties_paid = totals["penalties"]

    loan.total_paid = (
        loan.principal_paid + loan.interest_paid + loan.service_fee_paid + loan.penalties_paid
    )

    loan.remaining_balance = max((loan.amount or DEC_ZERO) - loan.principal_paid, DEC_ZERO)
    loan.status = "paid" if loan.remaining_balance <= DEC_ZERO else "unpaid"

    loan.save(update_fields=[
        "principal_paid", "interest_paid", "service_fee_paid",
        "penalties_paid", "total_paid", "remaining_balance", "status"
    ])


# -------------------
# Signals
# -------------------
@receiver(post_save, sender=Payment)
def update_loan_on_payment_save(sender, instance, **kwargs):
    if instance.loan_id:
        recalc_loan_totals(instance.loan)


@receiver(post_delete, sender=Payment)
def update_loan_on_payment_delete(sender, instance, **kwargs):
    if instance.loan_id:
        recalc_loan_totals(instance.loan)


from decimal import Decimal, ROUND_HALF_UP
from django.db import models
from django.utils import timezone

DEC_ZERO = Decimal("0.00")


class TimeDeposit(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("closed", "Closed"),
    ]

    name = models.CharField(max_length=100, help_text="Unnamed Deposit")
    deposit_amount = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    annual_interest_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("2.00"), help_text="Annual interest rate in %")
    start_date = models.DateField(default=timezone.now)
    term_months = models.PositiveIntegerField(default=12, help_text="Total duration in months")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")

    # Computed fields
    current_balance = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)
    total_interest_earned = models.DecimalField(max_digits=12, decimal_places=2, default=DEC_ZERO)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.name} - ₱{self.deposit_amount:.2f}"

    @property
    def monthly_interest(self) -> Decimal:
        """Compute monthly interest based on annual rate."""
        monthly = (self.deposit_amount * (self.annual_interest_rate / Decimal("100"))) / 12
        return monthly.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def periods_elapsed(self) -> int:
        """Number of complete 3-month periods since start_date."""
        today = timezone.now().date()
        months_passed = (today.year - self.start_date.year) * 12 + (today.month - self.start_date.month)
        return months_passed // 3

    def update_earnings(self):
        """
        Automatically update total interest and current balance
        for all complete 3-month periods if deposit is active.
        """
        if self.status != "active":
            return

        periods = self.periods_elapsed
        if periods > 0:
            interest = self.monthly_interest * 3 * periods
            interest = interest.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            self.total_interest_earned = interest
            self.current_balance = (self.deposit_amount + interest).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            self.save(update_fields=["total_interest_earned", "current_balance"])
