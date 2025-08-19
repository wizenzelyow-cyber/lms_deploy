from django.db.models.signals import post_save
from django.dispatch import receiver
from django.db.models import Sum
from decimal import Decimal
from .models import Payment, Loan
from .models import Loan, DEC_ZERO, quantize_currency
from django.db.models.signals import pre_delete

DEC_ZERO = Decimal("0.00")

@receiver(post_save, sender=Payment)
def update_loan_after_payment(sender, instance, created, **kwargs):
    """
    After saving a Payment, update the linked loan's remaining balance & status.
    """
    loan = instance.loan
    total_paid = loan.payments.aggregate(total=Sum('amount'))['total'] or DEC_ZERO
    loan.total_paid = total_paid
    loan.remaining_balance = loan.net_amount - total_paid
    loan.status = 'paid' if loan.remaining_balance <= DEC_ZERO else 'unpaid'
    loan.save(update_fields=['total_paid', 'remaining_balance', 'status'])

@receiver(post_save, sender=Payment)
def update_loan_remaining_balance_on_save(sender, instance, created, **kwargs):
    loan = instance.loan  # single loan from Payment
    total_paid = loan.payments.aggregate(total=Sum('amount'))['total'] or 0
    loan.total_paid = total_paid
    loan.remaining_balance = loan.net_amount - total_paid
    loan.status = 'paid' if loan.remaining_balance <= 0 else 'unpaid'
    loan.save(update_fields=['total_paid', 'remaining_balance', 'status'])

@receiver(pre_delete, sender=Loan)
def subtract_cbu_on_loan_delete(sender, instance, **kwargs):
    """
    Subtract capital_build_up_amount from borrower's share capital before deleting the loan.
    """
    if instance.capital_build_up_amount:
        borrower = instance.borrower
        borrower.share_capital = quantize_currency(
            (borrower.share_capital or DEC_ZERO) - instance.capital_build_up_amount
        )
        if borrower.share_capital < DEC_ZERO:
            borrower.share_capital = DEC_ZERO
        borrower.save(update_fields=["share_capital"])   