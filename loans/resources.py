from import_export import resources
from .models import Payment, Loan

# Minimal resource for Payment
class PaymentResource(resources.ModelResource):
    class Meta:
        model = Payment
        fields = ('id', 'borrower', 'amount', 'penalties', 'payment_date', 'or_number')
        export_order = fields

# Minimal resource for Loan
class LoanResource(resources.ModelResource):
    class Meta:
        model = Loan
        fields = ('id', 'voucher_no', 'borrower', 'loan_type', 'amount', 'remaining_balance', 'status', 'loan_date', 'due_date')
        export_order = fields

# Minimal resource for Aging Report
class AgingResource(resources.ModelResource):
    class Meta:
        model = Loan
        fields = ('voucher_no', 'borrower', 'loan_type', 'amount', 'remaining_balance', 'status', 'due_date')
        export_order = fields
