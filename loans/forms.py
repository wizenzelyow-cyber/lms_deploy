from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.db.models.functions import Coalesce
from dal import autocomplete
from django.core.validators import MinValueValidator
from django_select2.forms import ModelSelect2Widget
from .models import Borrower, Loan, Payment, LoanType, DEC_ZERO

ZERO = Decimal("0.00")


def validate_decimal_places(value, places=2):
    """Ensure a decimal has no more than `places` decimal places."""
    try:
        dec_value = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError("Enter a valid number.")
    str_val = format(dec_value, "f")
    if "." in str_val and len(str_val.split(".")[1]) > places:
        raise ValidationError(f"Ensure no more than {places} decimal places.")


class CommaCleaningMixin:
    """Cleans numeric fields that may contain commas."""
    def clean(self):
        cleaned_data = super().clean()
        for field_name, field in self.fields.items():
            value = cleaned_data.get(field_name)
            if isinstance(field, (forms.DecimalField, forms.FloatField, forms.IntegerField)):
                if isinstance(value, str) and "," in value:
                    try:
                        cleaned_data[field_name] = Decimal(value.replace(",", ""))
                    except InvalidOperation:
                        self.add_error(field_name, "Invalid number format.")
        return cleaned_data


# ===============================
# Borrower Forms
# ===============================
class BorrowerForm(forms.ModelForm):
    share_capital = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[validate_decimal_places],
        widget=forms.NumberInput(attrs={"class": "form-control"})
    )

    class Meta:
        model = Borrower
        fields = ["name", "address", "contact_no", "email", "gender", "share_capital"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "address": forms.TextInput(attrs={"class": "form-control"}),
            "contact_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "gender": forms.Select(attrs={"class": "form-control"}),
        }

    def clean_share_capital(self):
        sc = self.cleaned_data.get("share_capital") or ZERO
        if sc < 0:
            raise ValidationError("Share capital cannot be negative.")
        return sc


class PublicBorrowerForm(CommaCleaningMixin, forms.ModelForm):
    """Simplified borrower form for public-facing loan applications."""
    class Meta:
        model = Borrower
        fields = ["name", "address", "contact_no", "email", "gender"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "address": forms.TextInput(attrs={"class": "form-control"}),
            "contact_no": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "gender": forms.Select(attrs={"class": "form-control"}),
        }


# ===============================
# Loan Forms
# ===============================
class LoanForm(forms.ModelForm):
    borrower = forms.ModelChoiceField(
        queryset=Borrower.objects.all(),
        widget=autocomplete.ModelSelect2(url="loans:borrower-autocomplete")
    )
    previous_loan = forms.ModelChoiceField(
        queryset=Loan.objects.all().order_by("-loan_date"),
        required=False,
        widget=forms.Select(attrs={"class": "form-control select2"})
    )
    interest_rate = forms.DecimalField(
        max_digits=5, decimal_places=2, required=False,
        validators=[validate_decimal_places],
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g. 5.00"}),
        label="Interest Rate (%)"
    )
    service_fee = forms.DecimalField(
        max_digits=5, decimal_places=2, required=False,
        validators=[validate_decimal_places],
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g. 2.00"}),
        label="Service Fee (%)"
    )
    remaining_balance = forms.DecimalField(
        max_digits=12, decimal_places=2, required=False, initial=ZERO,
        validators=[validate_decimal_places],
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        label="Manual Remaining Balance (for reloan)"
    )
    total_penalties = forms.DecimalField(
        max_digits=12, decimal_places=2, required=False, initial=ZERO,
        validators=[validate_decimal_places],
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        label="Manual Total Penalties (for reloan)"
    )

    class Meta:
        model = Loan
        fields = [
            "borrower", "loan_type", "amount", "interest_rate", "service_fee",
            "loan_term", "loan_date", "due_date", "previous_loan",
            "remaining_balance", "total_penalties"
        ]
        widgets = {
            "loan_type": forms.Select(attrs={"class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control"}),
            "loan_term": forms.NumberInput(attrs={"class": "form-control"}),
            "loan_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "due_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def _clean_decimal(self, field_name, default="0.00"):
        value = self.cleaned_data.get(field_name)
        try:
            return Decimal(value if value not in (None, "") else default).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        except (InvalidOperation, TypeError):
            raise ValidationError(f"Invalid value for {field_name.replace('_', ' ').title()}.")

    def clean_interest_rate(self):
        return self._clean_decimal("interest_rate", "0.00")

    def clean_service_fee(self):
        return self._clean_decimal("service_fee", "0.00")

    def clean_remaining_balance(self):
        return self._clean_decimal("remaining_balance", "0.00")

    def clean_total_penalties(self):
        return self._clean_decimal("total_penalties", "0.00")

    def clean(self):
        cleaned_data = super().clean()
        borrower = cleaned_data.get("borrower")
        new_amount = cleaned_data.get("amount")
        loan_type = cleaned_data.get("loan_type")

        if borrower and new_amount and loan_type:
            active_loans = Loan.objects.filter(borrower=borrower, status="unpaid", loan_type=loan_type)
            total_remaining = ZERO
            for loan in active_loans:
                amt = loan.amount or ZERO
                interest = amt * ((loan.interest_rate or ZERO) / Decimal("100"))
                service = amt * ((loan.service_fee or ZERO) / Decimal("100"))
                penalties = loan.total_penalties or ZERO
                paid = loan.payments.aggregate(total=Coalesce(Sum("amount"), ZERO))["total"] or ZERO
                total_remaining += amt + interest + service + penalties - paid

            adjusted_amount = new_amount - total_remaining
            if adjusted_amount <= 0:
                raise ValidationError(
                    f"The borrower's unpaid balance (₱{total_remaining:.2f}) exceeds or equals the new loan amount."
                )
            cleaned_data["amount"] = adjusted_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return cleaned_data


# ===============================
# Payment Forms
# ===============================
class PaymentForm(forms.ModelForm):
    borrower = forms.ModelChoiceField(
        queryset=Borrower.objects.all().order_by("name"),
        widget=autocomplete.ModelSelect2(url="loans:borrower-autocomplete"),
    )

    loan = forms.ModelChoiceField(
        queryset=Loan.objects.none(),
        widget=autocomplete.ModelSelect2(url="loans:loan-autocomplete", forward=["borrower"]),
        required=True,
        label="Select Loan",
    )

    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        initial=DEC_ZERO,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        label="Amount",
    )

    interest_paid = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        initial=DEC_ZERO,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        label="Interest Paid",
    )

    penalties = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        initial=DEC_ZERO,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
        label="Penalties",
    )

    or_number = forms.CharField(widget=forms.TextInput(attrs={"class": "form-control"}))

    payment_date = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"})
    )

    class Meta:
        model = Payment
        fields = [
            "borrower", "loan", "amount", "interest_paid",
            "penalties", "or_number", "payment_date"
        ]

    def __init__(self, *args, **kwargs):
        borrower_id = kwargs.pop("borrower_id", None)
        super().__init__(*args, **kwargs)
        if borrower_id:
            self.fields["loan"].queryset = Loan.objects.filter(borrower_id=borrower_id, status="unpaid")
        elif self.instance.pk:
            self.fields["loan"].queryset = Loan.objects.filter(borrower=self.instance.borrower, status="unpaid")
        else:
            self.fields["loan"].queryset = Loan.objects.filter(status="unpaid")

    def clean(self):
        cleaned_data = super().clean()
        borrower = cleaned_data.get("borrower")
        loan = cleaned_data.get("loan")

        if borrower and loan and loan.borrower != borrower:
            raise ValidationError("Selected loan does not belong to the borrower.")

        cleaned_data["amount"] = cleaned_data.get("amount") or DEC_ZERO
        if not getattr(self.instance, "principal_paid", DEC_ZERO):
            cleaned_data["principal_paid"] = cleaned_data["amount"]

        return cleaned_data

    def save(self, commit=True):
        payment = super().save(commit=False)
        payment.amount = payment.amount or DEC_ZERO
        payment.principal_paid = getattr(payment, "principal_paid", payment.amount)
        payment.interest_paid = payment.interest_paid or DEC_ZERO
        payment.penalties = payment.penalties or DEC_ZERO
        payment.service_fee_paid = getattr(payment, "service_fee_paid", DEC_ZERO)
        if commit:
            payment.save()
        return payment


from django.forms import modelformset_factory
LoanPaymentFormSet = modelformset_factory(Payment, form=PaymentForm, extra=1, can_delete=True)


# ===============================
# Loan Computation Form
# ===============================
class LoanTypeSelect(ModelSelect2Widget):
    search_fields = ["name__icontains"]


class LoanComputationForm(forms.Form):
    loan_type = forms.ModelChoiceField(
        queryset=LoanType.objects.all(),
        label="Loan Type",
        widget=forms.Select(attrs={"class": "form-control"}),
        required=True,
    )

    amount = forms.DecimalField(
        label="Loan Amount",
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )

    interest_rate = forms.DecimalField(
        label="Interest Rate (%)",
        max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Enter percent, e.g. 2 for 2%",
    )
    service_fee = forms.DecimalField(
        label="Service Fee (%)",
        max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Enter percent, e.g. 2 for 2%",
    )
    capital_build_up = forms.DecimalField(
        label="Capital Build-Up (%)",
        max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Enter percent, e.g. 2 for 2%",
    )

    loan_balance = forms.DecimalField(
        label="Loan Balance",
        max_digits=12, decimal_places=2,
        required=False, initial=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    unpaid_interest = forms.DecimalField(
        label="Unpaid Interest",
        max_digits=12, decimal_places=2,
        required=False, initial=0,
        validators=[MinValueValidator(Decimal("0"))],
    )
    penalties = forms.DecimalField(
        label="Penalties",
        max_digits=12, decimal_places=2,
        required=False, initial=0,
        validators=[MinValueValidator(Decimal("0"))],
    )

    term_months = forms.IntegerField(
        label="Loan Term (months)",
        required=True,
        validators=[MinValueValidator(1)],
        help_text="e.g. 12, 24, 36",
    )

    def _q2(self, x: Decimal) -> Decimal:
        return (x or Decimal("0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def compute(self):
        amount = self.cleaned_data["amount"]
        interest_rate = self.cleaned_data["interest_rate"] / Decimal("100")
        service_fee_rate = self.cleaned_data["service_fee"] / Decimal("100")
        cbu_rate = self.cleaned_data["capital_build_up"] / Decimal("100")
        term = Decimal(str(self.cleaned_data["term_months"]))

        loan_balance = self.cleaned_data.get("loan_balance") or Decimal("0")
        unpaid_interest = self.cleaned_data.get("unpaid_interest") or Decimal("0")
        penalties = self.cleaned_data.get("penalties") or Decimal("0")

        principal_total = amount + loan_balance
        interest_total = amount * interest_rate + unpaid_interest
        service_total = amount * service_fee_rate
        cbu_total = amount * cbu_rate

        monthly_amort = (principal_total + interest_total + service_total + cbu_total + penalties) / term

        return {
            "principal_total": self._q2(principal_total),
            "interest_total": self._q2(interest_total),
            "service_total": self._q2(service_total),
            "cbu_total": self._q2(cbu_total),
            "monthly_amortization": self._q2(monthly_amort),
            "total_due": self._q2(principal_total + interest_total + service_total + cbu_total + penalties),
        }
class LoanApplicationForm(forms.ModelForm):
    borrower_name = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        label="Your Full Name",
    )
    interest_rate = forms.FloatField(
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g. 5"}),
        label="Interest Rate (%)",
    )
    service_fee = forms.FloatField(
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g. 2"}),
        label="Service Fee (%)",
    )

    class Meta:
        model = Loan
        fields = ["loan_type", "amount", "interest_rate", "service_fee", "loan_term", "loan_date", "due_date"]
        widgets = {
            "loan_type": forms.Select(attrs={"class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control"}),
            "loan_term": forms.NumberInput(attrs={"class": "form-control"}),
            "loan_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "due_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def clean_borrower_name(self):
        name = self.cleaned_data["borrower_name"]
        try:
            borrower = Borrower.objects.get(name__iexact=name)
        except Borrower.DoesNotExist:
            raise ValidationError("Borrower with this name does not exist.")
        return borrower

    def clean_interest_rate(self):
        return Decimal(self.cleaned_data.get("interest_rate")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def clean_service_fee(self):
        return Decimal(self.cleaned_data.get("service_fee")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def save(self, commit=True):
        loan = super().save(commit=False)
        loan.borrower = self.cleaned_data["borrower_name"]
        if commit:
            loan.save()
        return loan