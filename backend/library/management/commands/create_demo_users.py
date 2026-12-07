from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from library.models import UserProfile, ensure_default_categories


class Command(BaseCommand):
    help = 'Create demo accounts for Librarian, Staff, and Student logins.'

    def handle(self, *args, **options):
        demo_users = [
            {
                'username': 'librarian1',
                'password': 'password123',
                'first_name': 'Eleanor',
                'last_name': 'Vance',
                'email': 'librarian@library.local',
                'role': 'LIBRARIAN',
                'staff_id': 'LIB-001',
                'department': 'Chief Archive',
            },
            {
                'username': 'staff1',
                'password': 'password123',
                'first_name': 'Marcus',
                'last_name': 'Chen',
                'email': 'staff@library.local',
                'role': 'STAFF',
                'staff_id': 'STF-104',
                'department': 'Circulation Desk',
            },
            {
                'username': '1KT24IS042',
                'password': 'password123',
                'first_name': 'Aarav',
                'last_name': 'Sharma',
                'email': 'student@library.local',
                'role': 'STUDENT',
                'student_id': '1KT24IS042',
                'department': 'Information Science',
            },
        ]

        ensure_default_categories()
        self.stdout.write(self.style.SUCCESS('Default book categories ready.'))

        for entry in demo_users:
            user, created = User.objects.get_or_create(
                username=entry['username'],
                defaults={
                    'first_name': entry['first_name'],
                    'last_name': entry['last_name'],
                    'email': entry['email'],
                },
            )
            if created:
                user.set_password(entry['password'])
                user.save()

            UserProfile.objects.update_or_create(
                user=user,
                defaults={
                    'role': entry['role'],
                    'student_id': entry.get('student_id', ''),
                    'staff_id': entry.get('staff_id', ''),
                    'department': entry.get('department', ''),
                },
            )
            status = 'Created' if created else 'Updated'
            self.stdout.write(
                self.style.SUCCESS(
                    f"{status} {entry['role']} user: {entry['username']} / {entry['password']}"
                )
            )

