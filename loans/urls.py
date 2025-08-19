from django.contrib.auth import views as auth_views
from django.urls import path, include
from . import views
from .views import backup_sqlite

app_name = "loans"

urlpatterns = [
    # -----------------------------
    # Dashboard
    # -----------------------------
    path("", views.dashboard, name="dashboard"),

    # -----------------------------
    # Authentication
    # -----------------------------
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="registration/login.html"),
        name="login"
    ),
    path(
        "logout/",
        auth_views.LogoutView.as_view(
            template_name="registration/logged_out.html",
            next_page="loans:dashboard"
        ),
        name="logout"
    ),

    # -----------------------------
    # Borrowers
    # -----------------------------
    path("borrowers/", views.borrower_list, name="borrower-list"),
    path("borrowers/add/", views.add_borrower, name="add-borrower"),
    path("borrowers/<int:pk>/edit/", views.edit_borrower, name="edit-borrower"),
    path("borrowers/<int:pk>/delete/", views.delete_borrower, name="delete-borrower"),
    path("borrowers/<int:pk>/pdf/", views.borrower_pdf_report, name="borrower-pdf-report"),
    path("borrowers/<int:pk>/history/", views.borrower_loan_history, name="borrower-loan-history"),
    path("borrowers/<int:pk>/history/export/", views.export_borrower_loan_history_pdf, name="export-borrower-history-pdf"),
    path("borrower-autocomplete/", views.BorrowerAutocomplete.as_view(), name="borrower-autocomplete"),

    # -----------------------------
    # Loans
    # -----------------------------
    path("loans/add/", views.add_loan, name="add-loan"),
    path("loans/<int:pk>/edit/", views.edit_loan, name="edit-loan"),
    path("loans/<int:pk>/delete/", views.delete_loan, name="delete-loan"),
    path("loans/<int:loan_id>/", views.loan_detail, name="loan-detail"),
    path("loans/<int:pk>/pdf/", views.loan_pdf, name="loan-pdf"),
    path("loans/<int:loan_id>/schedule/", views.loan_schedule_view, name="loan-schedule"),

    # -----------------------------
    # Payments
    # -----------------------------
    path("payments/", views.payment_list, name="payment-list"),
    path("borrowers/<int:borrower_id>/add-payment/", views.add_payment, name="add-payment"),
    path("payments/record/", views.record_payment, name="record-payment"),

    # -----------------------------
    # Reports
    # -----------------------------
    path("reports/loan/", views.generate_loan_report, name="loan-report"),
    path("reports/loan/preview/", views.loan_report_preview, name="loan-report-preview"),

    # -----------------------------
    # Overview
    # -----------------------------
    path("overview/", views.borrower_overview, name="borrower-overview"),

    # -----------------------------
    # AJAX Endpoints
    # -----------------------------
    path("ajax/get_loans/", views.ajax_get_loans, name="ajax-get-loans"),
    path("loan-autocomplete/", views.LoanAutocomplete.as_view(), name="loan-autocomplete"),
    path("loan-aging-report/", views.loan_aging_report, name="loan_aging_report"),

    # -----------------------------
    # Loan Computation
    # -----------------------------
    path("loan-computation/", views.loan_computation, name="loan_computation"),

    # -----------------------------
    # Select2 (searchable dropdown)
    # -----------------------------
    path("select2/", include("django_select2.urls", namespace="django_select2")),

    # -----------------------------
    # System Backup
    # -----------------------------
    path('backup/<str:backup_type>/', backup_sqlite, name='backup_sqlite'),
]
