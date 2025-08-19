# loans/admin.py

import csv
import io
import json
from decimal import Decimal
from datetime import date
from .models import TimeDeposit

from django.contrib import admin, messages
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.urls import path, reverse, NoReverseMatch
from django.utils.html import format_html

from import_export import resources, fields
from import_export.admin import ExportMixin
from import_export.formats.base_formats import CSV, XLSX, JSON, HTML, YAML

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from .models import Borrower, Loan, Payment, LoanType, recalc_loan_totals, DEC_ZERO
from .forms import BorrowerForm, LoanForm, PaymentForm
from django.db.models import Sum, DecimalField, Value
from django.db.models.functions import Coalesce

# ===============================
# Helper Functions
# ===============================
ZERO = Decimal("0.00")


def _safe_decimal(val):
    try:
        return Decimal(val or 0)
    except Exception:
        try:
            return Decimal(str(val))
        except Exception:
            return ZERO


def _fmt(val):
    return f"{_safe_decimal(val):,.2f}"


# ===============================
# Import/Export Resources
# ===============================
class BorrowerResource(resources.ModelResource):
    class Meta:
        model = Borrower
        fields = ('id', 'name', 'contact_no', 'email', 'gender', 'share_capital', 'created_at')


class LoanResource(resources.ModelResource):
    interest_amount = fields.Field(attribute='interest_amount', column_name='interest_amount')
    service_fee_amount = fields.Field(attribute='service_fee_amount', column_name='service_fee_amount')
    net_amount = fields.Field(attribute='net_amount', column_name='net_amount')
    monthly_amortization = fields.Field(attribute='monthly_amortization', column_name='monthly_amortization')
    total_paid = fields.Field(attribute='total_paid', column_name='total_paid')
    remaining_balance = fields.Field(attribute='remaining_balance', column_name='remaining_balance')

    interest_paid = fields.Field(column_name='interest_paid')
    penalties_paid = fields.Field(column_name='penalties_paid')
    total_amount_paid = fields.Field(column_name='total_amount_paid')

    class Meta:
        model = Loan
        fields = (
            'id', 'voucher_no', 'borrower__name', 'loan_term', 'loan_type__name', 'amount',
            'interest_rate', 'interest_amount', 'service_fee', 'service_fee_amount',
            'capital_build_up_amount', 'net_amount', 'monthly_amortization',
            'interest_paid', 'penalties_paid', 'total_amount_paid',
            'total_paid', 'remaining_balance', 'status', 'loan_date', 'due_date',
        )
        export_order = fields

    def dehydrate_interest_paid(self, loan):
        return loan.payments.aggregate(total=Sum("interest_paid"))["total"] or 0

    def dehydrate_penalties_paid(self, loan):
        return loan.payments.aggregate(total=Sum("penalties"))["total"] or 0

    def dehydrate_total_amount_paid(self, loan):
        # Sum only the actual payment amounts, without double counting interest or penalties
        return loan.payments.aggregate(total=Sum("amount"))["total"] or 0

class PaymentResource(resources.ModelResource):
    loan_voucher = fields.Field(column_name='Loan Voucher')
    loan_type = fields.Field(column_name='Loan Type')

    class Meta:
        model = Payment
        fields = (
            'id', 'borrower__name', 'loan_voucher', 'loan_type',
            'amount', 'principal_paid', 'interest_paid', 'penalties',
            'or_number', 'payment_date', 'created_at',
        )
        export_order = fields

    def dehydrate_loan_voucher(self, payment):
        return payment.loan.voucher_no if payment.loan else "—"

    def dehydrate_loan_type(self, payment):
        return payment.loan.loan_type.name if payment.loan and payment.loan.loan_type else "—"
    
class TimeDepositResource(resources.ModelResource):
    class Meta:
        model = TimeDeposit
        fields = (
            "id",
            "name",
            "deposit_amount",
            "annual_interest_rate",
            "start_date",
            "term_months",
            "status",
            "current_balance",
            "total_interest_earned",
            "created_at",
        )    


# ===============================
# Export Actions
# ===============================
def export_as_csv(modeladmin, request, queryset):
    meta = modeladmin.model._meta
    field_names = [f.name for f in meta.fields]
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename={meta.verbose_name_plural}.csv'
    writer = csv.writer(response)
    writer.writerow(field_names)
    for obj in queryset:
        writer.writerow([getattr(obj, f, '') for f in field_names])
    return response
export_as_csv.short_description = "Export Selected as CSV"


def export_as_json(modeladmin, request, queryset):
    data = list(queryset.values())
    response = HttpResponse(json.dumps(data, indent=2, default=str), content_type='application/json')
    response['Content-Disposition'] = f'attachment; filename={modeladmin.model._meta.verbose_name_plural}.json'
    return response
export_as_json.short_description = "Export Selected as JSON"


def export_as_pdf(modeladmin, request, queryset):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    y = h - 50
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, f"{modeladmin.model._meta.verbose_name_plural.title()} Report")
    y -= 30
    c.setFont("Helvetica", 10)
    for obj in queryset:
        c.drawString(50, y, f"ID: {obj.pk} | {obj}")
        y -= 14
        if y < 50:
            c.showPage()
            y = h - 50
    c.showPage()
    c.save()
    buf.seek(0)
    response = HttpResponse(buf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename={modeladmin.model._meta.verbose_name_plural}.pdf'
    return response
export_as_pdf.short_description = "Export Selected as PDF"


# ===============================
# LoanType Admin
# ===============================
@admin.register(LoanType)
class LoanTypeAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)
    ordering = ('name',)


# ===============================
# Borrower Admin
# ===============================
@admin.register(Borrower)
class BorrowerAdmin(ExportMixin, admin.ModelAdmin):
    form = BorrowerForm
    resource_class = BorrowerResource
    formats = [CSV, JSON, HTML, YAML, XLSX]
    list_display = (
        'name', 'share_capital_display', 'contact_no', 'email', 'gender',
        'created_at', 'loan_history_link', 'pdf_report_link'
    )
    search_fields = ('name', 'contact_no', 'email')
    list_filter = ('gender',)
    ordering = ('-created_at',)
    actions = [export_as_csv, export_as_json, export_as_pdf]
    list_per_page = 50

    def share_capital_display(self, obj):
        return _fmt(obj.share_capital)
    share_capital_display.short_description = "Share Capital"

    def loan_history_link(self, obj):
        url = reverse('admin:loans_loan_changelist') + f'?borrower__id__exact={obj.pk}'
        return format_html('<a class="button" href="{}" target="_blank">View History</a>', url)
    loan_history_link.short_description = 'Loan History'

    def pdf_report_link(self, obj):
        try:
            url = reverse('loans:borrower-pdf-report', args=[obj.pk])
            return format_html('<a class="button" href="{}" target="_blank">PDF Report</a>', url)
        except NoReverseMatch:
            return format_html('<span style="color: #999;">No PDF link</span>')
    pdf_report_link.short_description = "PDF Report"

    class Media:
        css = {
            'all': ('admin/css/custom_admin.css',)
        }


# ===============================
# Payment Admin
# ===============================
@admin.register(Payment)
class PaymentAdmin(ExportMixin, admin.ModelAdmin):
    form = PaymentForm
    resource_class = PaymentResource
    formats = [CSV, JSON, HTML, YAML, XLSX]
    actions = [export_as_csv, export_as_json, export_as_pdf]

    autocomplete_fields = ("loan", "borrower")
    list_display = (
        "or_number", "loan_voucher_display", "borrower", "loan_type_display",
        "principal_paid_display", "interest_paid_display", "penalties_display",
        "payment_date", "created_at"
    )
    list_filter = ("payment_date", "loan__loan_type")
    search_fields = ("or_number", "borrower__name", "loan__voucher_no")
    ordering = ("-payment_date", "-created_at")
    date_hierarchy = "payment_date"
    list_per_page = 50

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "borrower", "loan", "loan__loan_type"
        )

    @admin.display(description="Loan Voucher")
    def loan_voucher_display(self, obj):
        return obj.loan.voucher_no if obj.loan else "—"

    @admin.display(description="Loan Type")
    def loan_type_display(self, obj):
        return obj.loan.loan_type.name if obj.loan and obj.loan.loan_type else "—"

    @admin.display(description="Principal Paid")
    def principal_paid_display(self, obj):
        return _fmt(obj.principal_paid)

    @admin.display(description="Interest Paid")
    def interest_paid_display(self, obj):
        return _fmt(obj.interest_paid)

    @admin.display(description="Penalties Paid")
    def penalties_display(self, obj):
        return _fmt(obj.penalties)

    @admin.display(description="Amount Paid")
    def amount_display(self, obj):
        return _fmt(obj.amount)

    # ---------------- Custom Add Payment View ----------------
    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path("add-payment/", self.admin_site.admin_view(self.add_payment_view), name="add_payment"),
        ]
        return custom_urls + urls

    def add_payment_view(self, request):
        borrower_id = request.GET.get("borrower")
        form = PaymentForm(request.POST or None, borrower_id=borrower_id)

        if request.method == "POST" and form.is_valid():
            borrower = form.cleaned_data["borrower"]
            loan = form.cleaned_data["loan"]

            amount = form.cleaned_data.get("amount") or DEC_ZERO
            interest_paid = form.cleaned_data.get("interest_paid") or DEC_ZERO
            penalties = form.cleaned_data.get("penalties") or DEC_ZERO
            principal_paid = max(amount - (interest_paid + penalties), DEC_ZERO)

            payment = Payment.objects.create(
                borrower=borrower,
                loan=loan,
                amount=amount,
                principal_paid=principal_paid,
                interest_paid=interest_paid,
                penalties=penalties,
                or_number=form.cleaned_data["or_number"],
                payment_date=form.cleaned_data["payment_date"],
            )

            recalc_loan_totals(loan)

            messages.success(request, "Payment successfully recorded.")
            return redirect("..")

        context = {
            **self.admin_site.each_context(request),
            "form": form,
            "borrower_id": borrower_id,
            "title": "Add Payment",
        }
        return render(request, "loans/add_payment.html", context)


# ===============================
# Loan Admin
# ===============================
@admin.register(Loan)
class LoanAdmin(ExportMixin, admin.ModelAdmin):
    form = LoanForm
    resource_class = LoanResource
    formats = [CSV, JSON, HTML, YAML, XLSX]
    autocomplete_fields = ['borrower']

    list_display = (
        'voucher_no', 'borrower', 'loan_type', 'loan_term_display',
        'amount_display', 'principal_paid_display', 'total_interest_display',
        'total_service_fee_display', 'net_amount_display', 'total_penalties_display',
        'remaining_balance_display', 'status',
    )
    list_filter = ('loan_type', 'loan_date', 'due_date', 'status')
    search_fields = ('voucher_no', 'borrower__name', 'loan_type__name')
    ordering = ('-loan_date',)
    list_per_page = 50
    change_list_template = "loans/loan_changelist.html"

    readonly_fields = (
        'amount_display', 'principal_paid_display', 'total_interest_display',
        'total_service_fee_display', 'net_amount_display', 'total_penalties_display',
        'remaining_balance_display',
    )

    fieldsets = (
        (None, {'fields': (
            'voucher_no', 'borrower', 'loan_type', 'amount', 'previous_loan', 'capital_build_up_percent',
            'interest_rate', 'service_fee', 'loan_term', 'loan_date', 'due_date'
        )}),
        ('Calculated Fields (Read-only)', {'fields': (
            'amount_display', 'principal_paid_display', 'total_interest_display',
            'total_service_fee_display', 'net_amount_display', 'total_penalties_display',
            'remaining_balance_display', 'status'
        )}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('borrower', 'loan_type').prefetch_related('payments')

    # Display Methods
    def loan_term_display(self, obj):
        return str(obj.loan_term) if getattr(obj, "loan_term", None) else "N/A"
    loan_term_display.short_description = "Loan Term"

    @admin.display(description="Amount")
    def amount_display(self, obj):
        return f"{obj.amount:.2f}"

    @admin.display(description="Total Principal Paid")
    def principal_paid_display(self, obj):
        return f"{obj.principal_paid:.2f}"

    @admin.display(description="Total Interest Paid")
    def total_interest_display(self, obj):
        return f"{obj.interest_paid:.2f}"

    @admin.display(description="Total Service Fee Paid")
    def total_service_fee_display(self, obj):
        return f"{obj.service_fee_paid:.2f}"

    @admin.display(description="Net Amount")
    def net_amount_display(self, obj):
        return f"{obj.net_amount:.2f}"

    @admin.display(description="Total Penalties Paid")
    def total_penalties_display(self, obj):
        return f"{obj.total_penalties:.2f}"

    @admin.display(description="Remaining Balance")
    def remaining_balance_display(self, obj):
        return f"{obj.remaining_balance:.2f}"

    # Export Actions
    actions = [export_as_csv, export_as_pdf]

    # Custom URLs for Aging Report
    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('aging-report/', self.admin_site.admin_view(self.aging_report), name='loan_aging_report'),
            path('aging-export/<str:fmt>/', self.admin_site.admin_view(self.loan_aging_export), name='loan_aging_export'),
        ]
        return custom_urls + urls

    # Aging Report
    def aging_report(self, request):
        today = date.today()
        loans = Loan.objects.select_related("borrower", "loan_type")
        buckets = {
            "Current (0-30 days)": [],
            "31-60 days overdue": [],
            "61+ days overdue": []
        }

        for loan in loans:
            due = loan.due_date
            days_overdue = (today - due).days if due else 0
            if days_overdue <= 30:
                buckets["Current (0-30 days)"].append(loan)
            elif days_overdue <= 60:
                buckets["31-60 days overdue"].append(loan)
            else:
                buckets["61+ days overdue"].append(loan)

        export_urls = {
            fmt: reverse(
               f'admin:{self.model._meta.app_label}_{self.model._meta.model_name}_loan_aging_export',
                args=[fmt]
            ) for fmt in ['csv', 'xlsx', 'pdf', 'json', 'yaml']
        }

        context = dict(
            self.admin_site.each_context(request),
            aging_buckets=buckets,
            export_urls=export_urls,
            today=today
        )
        return render(request, "loans/aging_report.html", context)

    def loan_aging_export(self, request, fmt):
        today = date.today()
        loans = Loan.objects.select_related("borrower", "loan_type").prefetch_related("payments")
        buckets = {
            "Current (0-30 days)": [],
            "31-60 days overdue": [],
            "61+ days overdue": []
        }

        for loan in loans:
            due = loan.due_date
            days_overdue = (today - due).days if due else 0
            if days_overdue <= 30:
                buckets["Current (0-30 days)"].append(loan)
            elif days_overdue <= 60:
                buckets["31-60 days overdue"].append(loan)
            else:
                buckets["61+ days overdue"].append(loan)

        if fmt.lower() == "csv" or fmt.lower() == "xlsx":
            import pandas as pd

            rows = []
            for bucket_name, loan_list in buckets.items():
                for loan in loan_list:
                    days = (today - loan.due_date).days if loan.due_date else 0
                    rows.append({
                        "Bucket": bucket_name,
                        "Borrower": loan.borrower.name if loan.borrower else "-",
                        "Loan Type": loan.loan_type.name if loan.loan_type else "-",
                        "Amount": float(loan.amount),
                        "Due Date": loan.due_date,
                        "Days Overdue": days,
                    })
            df = pd.DataFrame(rows)
            if fmt.lower() == "csv":
                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = 'attachment; filename="loan_aging.csv"'
                df.to_csv(path_or_buf=response, index=False)
                return response
            elif fmt.lower() == "xlsx":
                response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                response['Content-Disposition'] = 'attachment; filename="loan_aging.xlsx"'
                df.to_excel(response, index=False)
                return response

        elif fmt.lower() == "pdf":
            buf = io.BytesIO()
            p = canvas.Canvas(buf, pagesize=letter)
            width, height = letter
            y = height - 50
            p.setFont("Helvetica-Bold", 12)
            p.drawString(50, y, "Loan Aging Report")
            y -= 30
            p.setFont("Helvetica", 10)
            for bucket_name, loan_list in buckets.items():
                for loan in loan_list:
                    days = (today - loan.due_date).days if loan.due_date else 0
                    line = f"{bucket_name} | {loan.borrower.name if loan.borrower else '-'} | {loan.loan_type.name if loan.loan_type else '-'} | {loan.amount:.2f} | {loan.due_date} | {days} days"
                    p.drawString(50, y, line)
                    y -= 14
                    if y < 50:
                        p.showPage()
                        y = height - 50
            p.save()
            buf.seek(0)
            response = HttpResponse(buf, content_type='application/pdf')
            response['Content-Disposition'] = 'attachment; filename="loan_aging.pdf"'
            return response

        elif fmt.lower() == "json":
            data = []
            for bucket_name, loan_list in buckets.items():
                for loan in loan_list:
                    days = (today - loan.due_date).days if loan.due_date else 0
                    data.append({
                        "bucket": bucket_name,
                        "borrower": loan.borrower.name if loan.borrower else "-",
                        "loan_type": loan.loan_type.name if loan.loan_type else "-",
                        "amount": float(loan.amount),
                        "due_date": str(loan.due_date),
                        "days_overdue": days
                    })
            response = HttpResponse(json.dumps(data, indent=2), content_type='application/json')
            response['Content-Disposition'] = 'attachment; filename="loan_aging.json"'
            return response

        elif fmt.lower() == "yaml":
            import yaml
            data = []
            for bucket_name, loan_list in buckets.items():
                for loan in loan_list:
                    days = (today - loan.due_date).days if loan.due_date else 0
                    data.append({
                        "bucket": bucket_name,
                        "borrower": loan.borrower.name if loan.borrower else "-",
                        "loan_type": loan.loan_type.name if loan.loan_type else "-",
                        "amount": float(loan.amount),
                        "due_date": str(loan.due_date),
                        "days_overdue": days
                    })
            response = HttpResponse(yaml.dump(data), content_type='application/x-yaml')
            response['Content-Disposition'] = 'attachment; filename="loan_aging.yaml"'
            return response
        else:
            messages.error(request, "Unsupported format")
            return redirect(request.META.get('HTTP_REFERER', ".."))


@admin.register(TimeDeposit)
class TimeDepositAdmin(ExportMixin, admin.ModelAdmin):
    resource_class = TimeDepositResource

    list_display = (
        "name",                  # Deposit name or label
        "deposit_amount",        # Principal amount
        "annual_interest_rate",  # Annual interest rate
        "term_months",           # Duration in months
        "monthly_interest",      # Computed monthly interest
        "total_interest_earned", # Total interest earned so far
        "current_balance",       # Deposit + interest
        "start_date",            # Deposit start date
        "status",                # Active / Closed
    )
    list_filter = ("status", "start_date")   # Filter deposits by status or date
    search_fields = ("name",)                # Search by deposit name
    readonly_fields = ("monthly_interest", "total_interest_earned", "current_balance")
    ordering = ("-start_date",)              # Show newest deposits first

    actions = ["update_selected_earnings"]

    @admin.action(description="Update interest for selected deposits")
    def update_selected_earnings(self, request, queryset):
        updated_count = 0
        for deposit in queryset:
            deposit.update_earnings()
            updated_count += 1
        self.message_user(request, f"Updated earnings for {updated_count} deposit(s).")