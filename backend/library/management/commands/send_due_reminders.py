from django.core.management.base import BaseCommand

from library.models import send_three_day_due_reminders, sync_overdue_and_fines


class Command(BaseCommand):
    help = 'Send 3-day due date notifications via email and mobile SMS, and sync overdue fines.'

    def handle(self, *args, **options):
        sync_overdue_and_fines()
        count = send_three_day_due_reminders()
        self.stdout.write(self.style.SUCCESS(f'Dispatched {count} due-date reminder(s).'))

