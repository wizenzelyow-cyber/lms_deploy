# loans/views.py
from __future__ import annotations

import io
import os
import shutil
import csv
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import DecimalField, OuterRef, Sum, Value
from django.db.models.functions import Coalesce, ExtractYear
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import get_template
from django.conf import settings
from django.db.models import Prefetch, Sum

from dal import autocomplete
from xhtml2pdf import pisa
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas as Canvas
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill

from .forms import (
    BorrowerForm,
    LoanApplicationForm,
    LoanForm,
    PaymentForm,
    PublicBorrowerForm,
    LoanComputationForm,
)
from .models import Borrower, Loan, Payment

# -----------------------------
# Constants & helpers
# -----------------------------
DEC_ZERO = Decimal("0.00")
DEC_ONE_HUNDRED = Decimal("100.00")


def _q(value: Decimal | float | int | None) -> Decimal:
    try:
        return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError):
        return DEC_ZERO


def _pdf_from_template(template_path: str, context: dict, filename: str) -> HttpResponse:
    html = get_template(template_path).render(context)
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    result = pisa.CreatePDF(html, dest=response)
    if result.err:
        return HttpResponse("Error generating PDF", status=500)
    return response


def _ir_sf_fractions(interest_rate: Decimal, service_fee: Decimal) -> tuple[Decimal, Decimal]:
    ir = _q(interest_rate)
    sf = _q(service_fee)
    ir_frac = ir / DEC_ONE_HUNDRED if ir > 1 else ir
    sf_frac = sf / DEC_ONE_HUNDRED if sf > 1 else sf
    return ir_frac, sf_frac


# -----------------------------
# Autocomplete endpoints
# -----------------------------
class BorrowerAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        qs = Borrower.objects.all()
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs


class LoanAutocomplete(autocomplete.Select2QuerySetView):
    def get_queryset(self):
        qs = Loan.objects.all()
        borrower_id = self.forwarded.get("borrower")
        if borrower_id:
            qs = qs.filter(borrower_id=borrower_id, status="unpaid")
        if self.q:
            qs = qs.filter(id__icontains=self.q)
        return qs


# -----------------------------
# Dashboard
# -----------------------------
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.db.models.functions import Coalesce, ExtractYear
from decimal import Decimal
from .models import Loan, Borrower, Payment, DEC_ZERO

@login_required
def dashboard(request):
    loans_qs = Loan.objects.all()

    # Initialize totals
    total_loan_amount = DEC_ZERO
    total_interest = DEC_ZERO
    total_service_fee = DEC_ZERO
    total_remaining = DEC_ZERO
    total_penalties = DEC_ZERO

    # Calculate totals using model properties
    for loan in loans_qs:
        amt = loan.amount or DEC_ZERO
        interest_amt = loan.interest_amount  # use Loan model property
        service_fee_amt = loan.service_fee_amount  # use Loan model property
        penalties_amt = getattr(loan, "total_penalties", DEC_ZERO) or DEC_ZERO
        remaining = getattr(loan, "remaining_balance", amt + interest_amt + service_fee_amt + penalties_amt) or DEC_ZERO

        total_loan_amount += amt
        total_interest += interest_amt
        total_service_fee += service_fee_amt
        total_remaining += remaining
        total_penalties += penalties_amt

    # Aggregate payments
    pay_aggs = Payment.objects.aggregate(
        total_paid=Coalesce(Sum('amount'), DEC_ZERO),
        total_interest_paid=Coalesce(Sum('interest_paid'), DEC_ZERO),
        total_penalties_paid=Coalesce(Sum('penalties'), DEC_ZERO),
        total_service_fee_paid=Coalesce(Sum('service_fee_paid'), DEC_ZERO),
    )

    # Total share capital
    total_share_capital = Borrower.objects.aggregate(
        total=Coalesce(Sum('share_capital'), DEC_ZERO)
    )['total'] or DEC_ZERO

    # Loan per year for charting
    loan_years_qs = Loan.objects.annotate(
        year=ExtractYear("loan_date")
    ).values("year").annotate(
        total=Coalesce(Sum("amount"), DEC_ZERO)
    ).order_by("year")

    loan_years = [entry["year"] for entry in loan_years_qs]
    loan_totals = [float(entry["total"]) for entry in loan_years_qs]

    # Total payments info
    total_payments = Payment.objects.count()
    total_payment_amount = pay_aggs["total_paid"] or DEC_ZERO

    context = {
        "total_borrowers": Borrower.objects.count(),
        "active_loans": Loan.objects.filter(status="unpaid").count(),
        "total_loan_amount": total_loan_amount,
        "total_interest": total_interest,
        "total_service_fee": total_service_fee,
        "total_remaining": total_remaining,
        "total_penalties": total_penalties,
        "total_paid": pay_aggs["total_paid"],
        "total_interest_paid": pay_aggs["total_interest_paid"],
        "total_penalties": pay_aggs["total_penalties_paid"],
        "total_service_fee_paid": pay_aggs["total_service_fee_paid"],
        "total_share_capital": total_share_capital,
        "loan_years": loan_years,
        "loan_totals": loan_totals,
        "total_payments": total_payments,
        "total_payment_amount": total_payment_amount,
    }

    return render(request, "loans/dashboard.html", context)


# -----------------------------
# Borrower CRUD
# -----------------------------
@login_required
def borrower_list(request):
    borrowers = Borrower.objects.all().order_by("name")
    paginator = Paginator(borrowers, 50)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "loans/borrower_list.html", {"page_obj": page_obj})


@login_required
def add_borrower(request):
    if request.method == "POST":
        form = BorrowerForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Borrower added successfully.")
            return redirect("borrower-list")
        messages.error(request, "Please correct errors below.")
    else:
        form = BorrowerForm()
    return render(request, "loans/add_borrower.html", {"form": form})


@login_required
def edit_borrower(request, pk):
    borrower = get_object_or_404(Borrower, pk=pk)
    if request.method == "POST":
        form = BorrowerForm(request.POST, instance=borrower)
        if form.is_valid():
            form.save()
            messages.success(request, "Borrower updated successfully.")
            return redirect("borrower-list")
        messages.error(request, "Please correct errors below.")
    else:
        form = BorrowerForm(instance=borrower)
    return render(request, "loans/edit_borrower.html", {"form": form, "borrower": borrower})


@login_required
def delete_borrower(request, pk):
    borrower = get_object_or_404(Borrower, pk=pk)
    if request.method == "POST":
        borrower.delete()
        messages.success(request, "Borrower deleted successfully.")
        return redirect("borrower-list")
    return render(request, "loans/delete_borrower.html", {"borrower": borrower})


# -----------------------------
# Loan CRUD
# -----------------------------
@login_required
def loan_list(request):
    q = request.GET.get("q", "").strip()
    loans = Loan.objects.select_related("borrower", "loan_type").order_by("-loan_date")
    if q:
        loans = loans.filter(borrower__name__icontains=q)
    paginator = Paginator(loans, 50)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "loans/loan_list.html", {"page_obj": page_obj, "query": q})


@login_required
def add_loan(request):
    if request.method == "POST":
        form = LoanForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                loan = form.save(commit=False)
                loan.status = loan.status or "unpaid"
                loan.save()
            messages.success(request, "Loan created successfully.")
            return redirect("loan-list")
        messages.error(request, "Please correct errors below.")
    else:
        form = LoanForm()
    return render(request, "loans/add_loan.html", {"form": form})


@login_required
def edit_loan(request, pk):
    loan = get_object_or_404(Loan, pk=pk)
    if request.method == "POST":
        form = LoanForm(request.POST, instance=loan)
        if form.is_valid():
            with transaction.atomic():
                form.save()
            messages.success(request, "Loan updated successfully.")
            return redirect("loan-list")
        messages.error(request, "Please correct errors below.")
    else:
        form = LoanForm(instance=loan)
    return render(request, "loans/edit_loan.html", {"form": form, "loan": loan})


@login_required
def delete_loan(request, pk):
    loan = get_object_or_404(Loan, pk=pk)
    if request.method == "POST":
        loan.delete()
        messages.success(request, "Loan deleted successfully.")
        return redirect("loan-list")
    return render(request, "loans/delete_loan.html", {"loan": loan})


@login_required
def loan_detail(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)
    amt = _q(loan.amount)
    ir_frac, sf_frac = _ir_sf_fractions(loan.interest_rate or DEC_ZERO, loan.service_fee or DEC_ZERO)
    interest_amount = _q(amt * ir_frac)
    service_fee_amount = _q(amt * sf_frac)
    total_paid = _q(getattr(loan, "total_paid", DEC_ZERO) or DEC_ZERO)
    penalties = _q(getattr(loan, "total_penalties", DEC_ZERO) or DEC_ZERO)
    remaining_balance = _q(amt + interest_amount + service_fee_amount + penalties - total_paid)
    payments = loan.payments.all().order_by("-payment_date")
    context = {
        "loan": loan,
        "payments": payments,
        "total_paid": total_paid,
        "remaining_balance": remaining_balance,
        "interest_amount": interest_amount,
        "service_fee_amount": service_fee_amount,
        "net_amount": _q(amt - interest_amount - service_fee_amount),
    }
    return render(request, "loans/loan_detail.html", context)


@login_required
def loan_pdf(request, pk):
    loan = get_object_or_404(Loan, pk=pk)
    return _pdf_from_template("loans/loan_pdf.html", {"loan": loan}, f"loan_{loan.pk}.pdf")


# -----------------------------
# Public Loan Application
# -----------------------------
def apply_loan_view(request):
    if request.method == "POST":
        borrower_form = PublicBorrowerForm(request.POST)
        loan_form = LoanApplicationForm(request.POST)
        if borrower_form.is_valid() and loan_form.is_valid():
            with transaction.atomic():
                borrower = borrower_form.save()
                loan = loan_form.save(commit=False)
                loan.borrower = borrower
                loan.status = "pending"
                loan.save()
            return render(request, "loans/loan_application_success.html")
        messages.error(request, "Please correct the errors below.")
    else:
        borrower_form = PublicBorrowerForm()
        loan_form = LoanApplicationForm()
    return render(
        request,
        "loans/apply_loan.html",
        {"borrower_form": borrower_form, "loan_form": loan_form},
    )

# -----------------------------
# (CONTINUED: Payments, Reports, Aging, PDF/Excel, AJAX, Loan Computation, Backup)
# Full rewrite will continue with all remaining sections

# -----------------------------
# Payments
# -----------------------------
@login_required
def payment_list(request):
    payments = Payment.objects.select_related("borrower", "loan").order_by("-payment_date")
    paginator = Paginator(payments, 50)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "loans/payment_list.html", {"page_obj": page_obj})


@login_required
@login_required
def add_payment(request):
    # Limit initial fetch to 50 borrowers and 50 loans for performance
    borrowers = Borrower.objects.order_by("name")[:50]
    loans = Loan.objects.select_related("borrower", "loan_type")[:50]

    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            borrower = form.cleaned_data["borrower"]
            selected_loan = form.cleaned_data["loan"]
            amount = form.cleaned_data.get("amount") or DEC_ZERO
            interest_paid = form.cleaned_data.get("interest_paid") or DEC_ZERO
            penalties = form.cleaned_data.get("penalties") or DEC_ZERO
            or_number = form.cleaned_data.get("or_number")
            payment_date = form.cleaned_data.get("payment_date")

            if not selected_loan:
                messages.error(request, "Please select a valid loan.")
                return redirect("add_payment")

            with transaction.atomic():
                # Create payment (single FK relationship, no M2M)
                payment = Payment.objects.create(
                    borrower=borrower,
                    loan=selected_loan,
                    amount=amount,
                    interest_paid=interest_paid,
                    penalties=penalties,
                    or_number=or_number,
                    payment_date=payment_date,
                )

                # Update denormalized fields on Loan
                selected_loan.principal_paid = _q(getattr(selected_loan, "principal_paid", DEC_ZERO) + amount)
                selected_loan.interest_paid = _q(getattr(selected_loan, "interest_paid", DEC_ZERO) + interest_paid)
                selected_loan.penalties_paid = _q(getattr(selected_loan, "penalties_paid", DEC_ZERO) + penalties)

                # Compute remaining balance safely
                try:
                    remaining = selected_loan.remaining_balance
                except Exception:
                    ir_frac, sf_frac = _ir_sf_fractions(
                        selected_loan.interest_rate or DEC_ZERO,
                        selected_loan.service_fee or DEC_ZERO
                    )
                    amt = _q(selected_loan.amount)
                    est_interest = _q(amt * ir_frac)
                    est_service = _q(amt * sf_frac)
                    total_paid = _q(selected_loan.principal_paid)
                    remaining = _q(amt + est_interest + est_service - total_paid)

                if remaining <= DEC_ZERO:
                    selected_loan.status = "paid"

                selected_loan.save()

            messages.success(request, f"Payment recorded for Loan #{selected_loan.id}.")
            return redirect("add_payment")
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = PaymentForm()

    return render(
        request,
        "loans/add_payment.html",
        {"form": form, "borrowers": borrowers, "loans": loans},
    )


@login_required
def record_payment(request):
    if request.method == "POST":
        form = PaymentForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                payment = form.save(commit=False)
                payment.save()
                selected_loan = form.cleaned_data.get("loan")
                if selected_loan:
                    payment.loan = selected_loan
                    payment.save(update_fields=["loan"])
            messages.success(request, "Payment recorded successfully.")
            return redirect("payment-list")
    else:
        form = PaymentForm()
    return render(request, "loans/record_payment.html", {"form": form})


# -----------------------------
# Borrower overview & reports
# -----------------------------
@login_required
def borrower_overview(request):
    # Prefetch loans and their payments to avoid N+1 queries
    borrowers = Borrower.objects.prefetch_related(
        'loan_set__payments'
    ).order_by("name")

    overview_data = []

    for borrower in borrowers:
        # Only approved loans
        loans = [loan for loan in borrower.loan_set.all() if loan.status == "approved"]

        # Compute totals safely
        total_loan = sum((_q(loan.amount) for loan in loans), DEC_ZERO)
        total_paid = sum((_q(getattr(loan, "total_paid", DEC_ZERO)) for loan in loans), DEC_ZERO)
        balance = sum((_q(getattr(loan, "remaining_balance", DEC_ZERO)) for loan in loans), DEC_ZERO)

        overview_data.append({
            "borrower": borrower,
            "total_loan": total_loan,
            "total_paid": total_paid,
            "balance": balance,
        })

    return render(request, "loans/borrower_overview.html", {"overview_data": overview_data})


@login_required
def generate_loan_report(request):
    loans = Loan.objects.filter(status="approved").select_related("borrower", "loan_type")
    total_principal = loans.aggregate(total=Coalesce(Sum("amount"), DEC_ZERO))["total"] or DEC_ZERO
    total_interest = DEC_ZERO
    total_service = DEC_ZERO
    for loan in loans:
        amt = _q(loan.amount)
        ir_frac, sf_frac = _ir_sf_fractions(loan.interest_rate or DEC_ZERO, loan.service_fee or DEC_ZERO)
        total_interest += _q(amt * ir_frac)
        total_service += _q(amt * sf_frac)

    totals = {
        "principal": total_principal,
        "interest": total_interest,
        "service_fee": total_service,
        "penalties": loans.aggregate(total=Coalesce(Sum("total_penalties"), DEC_ZERO))["total"] or DEC_ZERO,
    }

    return _pdf_from_template("loans/loan_report.html", {"loans": loans, "totals": totals}, "loan_report.pdf")


@login_required
def loan_report_preview(request):
    return generate_loan_report(request)


# -----------------------------
# Loan schedule
# -----------------------------
@login_required
def loan_schedule_view(request, loan_id):
    loan = get_object_or_404(Loan, id=loan_id)
    schedule = loan.generate_amortization_schedule()
    return render(request, "loans/loan_schedule.html", {"loan": loan, "schedule": schedule})


# -----------------------------
# Borrower loan history & PDF
# -----------------------------
@login_required
def borrower_loan_history(request, borrower_id):
    borrower = get_object_or_404(Borrower, pk=borrower_id)
    loans = Loan.objects.filter(borrower=borrower).select_related("loan_type").annotate(
        total_paid=Coalesce(Sum("payments__amount"), Value(DEC_ZERO), output_field=DecimalField()),
        total_penalties_paid=Coalesce(Sum("payments__penalties"), Value(DEC_ZERO), output_field=DecimalField()),
    )

    loan_data = []
    for loan in loans:
        amt = _q(loan.amount)
        ir_frac, sf_frac = _ir_sf_fractions(loan.interest_rate or DEC_ZERO, loan.service_fee or DEC_ZERO)
        interest_amount = _q(amt * ir_frac)
        service_fee_amount = _q(amt * sf_frac)
        total_interest_paid = max(loan.total_paid - amt, DEC_ZERO)
        total_penalties_paid = loan.total_penalties_paid or DEC_ZERO
        remaining_balance = (amt + interest_amount + service_fee_amount + total_penalties_paid) - loan.total_paid

        loan_data.append({
            "loan": loan,
            "interest_amount": interest_amount,
            "service_fee_amount": service_fee_amount,
            "total_paid": loan.total_paid,
            "total_interest_paid": total_interest_paid,
            "total_penalties_paid": total_penalties_paid,
            "remaining_balance": _q(remaining_balance),
        })

    return render(request, "loans/borrower_loan_history.html", {"borrower": borrower, "loan_data": loan_data})


@login_required
def export_borrower_loan_history_pdf(request, borrower_id):
    borrower = get_object_or_404(Borrower, pk=borrower_id)
    loans = Loan.objects.filter(borrower=borrower)
    return _pdf_from_template(
        "loans/borrower_loan_history_pdf.html",
        {"borrower": borrower, "loans": loans},
        f"{borrower.name}_loan_history.pdf",
    )


# -----------------------------
# Borrower detailed PDF
# -----------------------------
@login_required
def borrower_pdf_report(request, pk):
    # Fetch borrower with related loans and payments
    borrower = get_object_or_404(
        Borrower.objects.prefetch_related(
            Prefetch('loans', queryset=Loan.objects.prefetch_related('payments'))
        ),
        pk=pk
    )
    loans = borrower.loans.all()
    # Table header
    data = [["Loan Type", "Amount", "Paid", "Interest Paid", "Penalties Paid", "Remaining"]]

    total_amount = total_paid = total_interest_paid = total_penalties_paid = total_remaining = DEC_ZERO

    for loan in loans:
        amount = loan.amount or DEC_ZERO
        paid = getattr(loan, "total_paid", DEC_ZERO) or DEC_ZERO
        interest_paid = loan.payments.aggregate(total_interest=Coalesce(Sum('interest_paid'), DEC_ZERO))["total_interest"]
        penalties_paid = loan.payments.aggregate(total_penalties=Coalesce(Sum('penalties'), DEC_ZERO))["total_penalties"]
        remaining = getattr(loan, "remaining_balance", amount - paid) or DEC_ZERO

        data.append([
            str(loan.loan_type),
            f"{amount:,.2f}",
            f"{paid:,.2f}",
            f"{interest_paid:,.2f}",
            f"{penalties_paid:,.2f}",
            f"{remaining:,.2f}"
        ])

        total_amount += amount
        total_paid += paid
        total_interest_paid += interest_paid
        total_penalties_paid += penalties_paid
        total_remaining += remaining

    # Add totals row
    data.append([
        "TOTAL",
        f"{total_amount:,.2f}",
        f"{total_paid:,.2f}",
        f"{total_interest_paid:,.2f}",
        f"{total_penalties_paid:,.2f}",
        f"{total_remaining:,.2f}"
    ])

    # Build PDF
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"Borrower Report: {borrower.name}", styles['Title']),
        Spacer(1, 12)
    ]

    table = Table(data, hAlign="LEFT")
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica')
    ]))
    story.append(table)

    doc.build(story)
    buffer.seek(0)
    return HttpResponse(buffer, content_type='application/pdf')

# -----------------------------
# Aging of receivables & export
# -----------------------------
@login_required
def loan_aging_report(request):
    today = date.today()
    aging_buckets = {'Current': [], '1-30 Days Overdue': [], '31-60 Days Overdue': [], '61+ Days Overdue': []}
    loans = Loan.objects.select_related('borrower', 'loan_type').prefetch_related('payments')

    for loan in loans:
        total_paid = loan.payments.aggregate(total=Sum('amount'))['total'] or DEC_ZERO
        remaining_balance = _q(loan.amount - total_paid)
        if remaining_balance <= 0:
            continue

        days_overdue = (today - loan.due_date).days if loan.due_date else 0
        if days_overdue <= 0:
            bucket_name = 'Current'
        elif days_overdue <= 30:
            bucket_name = '1-30 Days Overdue'
        elif days_overdue <= 60:
            bucket_name = '31-60 Days Overdue'
        else:
            bucket_name = '61+ Days Overdue'

        loan.remaining_balance = remaining_balance
        loan.days_overdue = max(days_overdue, 0)
        loan.penalty = (remaining_balance * Decimal('0.01') * (days_overdue // 30)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if days_overdue > 0 else DEC_ZERO

        aging_buckets[bucket_name].append(loan)

    export_urls = {'csv': '?export=csv', 'pdf': '?export=pdf', 'xlsx': '?export=xlsx'}
    export_format = request.GET.get('export', '').lower()

    # CSV export
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="loan_aging.csv"'
        writer = csv.writer(response)
        writer.writerow(['Bucket', 'Borrower', 'Loan Type', 'Amount', 'Due Date', 'Days Overdue', 'Remaining Balance', 'Penalty'])
        for bucket_name, loan_list in aging_buckets.items():
            for loan in loan_list:
                writer.writerow([
                    bucket_name,
                    loan.borrower.name if loan.borrower else '-',
                    loan.loan_type.name if loan.loan_type else '-',
                    f"{loan.amount:.2f}",
                    loan.due_date or '-',
                    loan.days_overdue,
                    f"{loan.remaining_balance:.2f}",
                    f"{loan.penalty:.2f}",
                ])
        return response

    # PDF export
    elif export_format == 'pdf':
        response = HttpResponse(content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="loan_aging.pdf"'
        p = Canvas.Canvas(response, pagesize=letter)
        width, height = letter
        y = height - 50

        p.setFont("Helvetica-Bold", 16)
        p.drawString(50, y, "Loan Aging Report")
        y -= 30

        p.setFont("Helvetica-Bold", 12)
        for bucket_name, loan_list in aging_buckets.items():
            p.setFillColor(colors.darkblue)
            p.drawString(50, y, f"{bucket_name} ({len(loan_list)})")
            y -= 20
            p.setFillColor(colors.black)
            p.setFont("Helvetica", 10)
            p.drawString(60, y, "Borrower | Loan Type | Amount | Due Date | Days Overdue | Remaining | Penalty")
            y -= 15
            for loan in loan_list:
                text = (
                    f"{loan.borrower.name if loan.borrower else '-'} | "
                    f"{loan.loan_type.name if loan.loan_type else '-'} | "
                    f"{loan.amount:.2f} | "
                    f"{loan.due_date or '-'} | "
                    f"{loan.days_overdue} | "
                    f"{loan.remaining_balance:.2f} | "
                    f"{loan.penalty:.2f}"
                )
                p.drawString(60, y, text)
                y -= 15
                if y < 50:
                    p.showPage()
                    y = height - 50
        p.showPage()
        p.save()
        return response

    # Excel export
    elif export_format == 'xlsx':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Loan Aging Report"

        headers = ['Bucket', 'Borrower', 'Loan Type', 'Amount', 'Due Date', 'Days Overdue', 'Remaining Balance', 'Penalty']
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
            cell.alignment = Alignment(horizontal="center")

        for bucket_name, loan_list in aging_buckets.items():
            for loan in loan_list:
                ws.append([
                    bucket_name,
                    loan.borrower.name if loan.borrower else '-',
                    loan.loan_type.name if loan.loan_type else '-',
                    float(loan.amount),
                    loan.due_date,
                    loan.days_overdue,
                    float(loan.remaining_balance),
                    float(loan.penalty)
                ])

        for column_cells in ws.columns:
            length = max(len(str(cell.value)) for cell in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = length + 5

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="loan_aging.xlsx"'
        wb.save(response)
        return response

    context = {'aging_buckets': aging_buckets, 'export_urls': export_urls, 'today': today}
    return render(request, 'loans/aging_report.html', context)


# -----------------------------
# AJAX helper to fetch loans by borrower
# -----------------------------
@login_required
def ajax_get_loans(request):
    borrower_id = request.GET.get("borrower_id")
    query = request.GET.get("q", "").strip()

    if not borrower_id and not query:
        return JsonResponse({"loans": []})

    loans = Loan.objects.select_related("loan_type").all()

    if borrower_id:
        loans = loans.filter(borrower_id=borrower_id)
    if query:
        loans = loans.filter(loan_type__name__icontains=query)

    # Limit results to 50 to prevent performance issues
    loans = loans[:50]

    data = [
        {
            "id": loan.id,
            "loan_type_name": loan.loan_type.name if loan.loan_type else "Loan",
            "amount": str(loan.amount or DEC_ZERO),
        }
        for loan in loans
    ]
    return JsonResponse({"loans": data})

# -----------------------------
# Loan computation
# -----------------------------
@login_required
def loan_computation(request):
    result = None
    if request.method == "POST":
        form = LoanComputationForm(request.POST)
        if form.is_valid():
            result = form.compute()
    else:
        form = LoanComputationForm()
    return render(request, "loans/loan_computation.html", {"form": form, "result": result})


# -----------------------------
# Backup configuration & function
# -----------------------------
BACKUP_DIR = os.path.join(settings.BASE_DIR, "backups")
DAILY_DIR = os.path.join(BACKUP_DIR, "daily")
WEEKLY_DIR = os.path.join(BACKUP_DIR, "weekly")
MAX_DAILY_BACKUPS = 7
MAX_WEEKLY_BACKUPS = 4

@login_required
def backup_sqlite(request, backup_type='daily'):
    target_dir = DAILY_DIR if backup_type.lower() == 'daily' else WEEKLY_DIR
    os.makedirs(target_dir, exist_ok=True)
    db_path = settings.DATABASES['default']['NAME']
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = os.path.join(target_dir, f"backup_{timestamp}.sqlite3")
    shutil.copy2(db_path, backup_file)
    backups = sorted(os.listdir(target_dir))
    max_backups = MAX_DAILY_BACKUPS if backup_type.lower() == 'daily' else MAX_WEEKLY_BACKUPS
    while len(backups) > max_backups:
        oldest_backup = os.path.join(target_dir, backups.pop(0))
        os.remove(oldest_backup)
    with open(backup_file, 'rb') as f:
        response = HttpResponse(f.read(), content_type='application/x-sqlite3')
        response['Content-Disposition'] = f'attachment; filename={os.path.basename(backup_file)}'
        return response
