from django.apps import AppConfig

class LoansConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'loans'

    def ready(self):
        # Import signals
        import loans.signals

        # Schedule TimeDeposit task only if Django Q is available
        try:
            from django_q.models import Schedule
            from django_q.tasks import schedule
            from django.utils.timezone import now

            # Schedule a recurring task for computing time deposit interest
            def schedule_time_deposit_task():
                schedule(
                    'loans.tasks.compute_time_deposit_interest',
                    schedule_type=Schedule.DAILY,  # run daily
                    repeats=-1,                     # repeat indefinitely
                    next_run=now()
                )

            schedule_time_deposit_task()

        except ImportError:
            # Django Q not installed, skip scheduling
            pass
        except Exception as e:
            # Catch other errors (e.g., table not yet created)
            import logging
            logging.warning(f"TimeDeposit scheduling skipped: {e}")
