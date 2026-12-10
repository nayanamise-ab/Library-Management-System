from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from library.codes import CODE39_TABLE, build_qr_matrix, render_barcode_svg, render_qr_svg
from library.models import (
    Book,
    BookAudit,
    BookIssue,
    BookRequest,
    Category,
    DueNotification,
    Fine,
    PortalInviteCode,
    ReportRecord,
    UserProfile,
    send_three_day_due_reminders,
    sync_overdue_and_fines,
)


class LibrarySystemTests(TestCase):
    def setUp(self):
        self.librarian = User.objects.create_user(username='lib1', password='secret123', first_name='Lib')
        UserProfile.objects.create(user=self.librarian, role='LIBRARIAN', staff_id='LIB-1')

        self.staff = User.objects.create_user(username='staff1', password='secret123', first_name='Staff')
        UserProfile.objects.create(user=self.staff, role='STAFF', staff_id='STF-1')

        self.student = User.objects.create_user(username='1KT24IS042', password='secret123', first_name='Stu')
        UserProfile.objects.create(user=self.student, role='STUDENT', student_id='1KT24IS042')

        self.cat = Category.objects.create(name='Computer Science & IT')

    def test_portal_select_renders_three_portals_without_admin(self):
        resp = self.client.get(reverse('portal_select'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Librarian Login')
        self.assertContains(resp, 'Staff Login')
        self.assertContains(resp, 'Student Login')
        self.assertNotContains(resp, 'Django Admin')

    def test_admin_login_route_is_absent(self):
        resp = self.client.get('/admin/')
        self.assertEqual(resp.status_code, 404)

    def test_each_role_logs_into_own_portal_and_dashboard(self):
        cases = [
            ('librarian', 'lib1', 'librarian_dashboard', 'Librarian Command Center'),
            ('staff', 'staff1', 'staff_dashboard', 'Front-Desk Circulation Workspace'),
            ('student', '1kt24is042', 'student_dashboard', 'Student Academic Hub'),
        ]
        for portal, username, dash_name, expected_heading in cases:
            self.client.post(reverse('role_logout'))
            resp = self.client.post(
                reverse('role_login', args=[portal]),
                {'username': username, 'password': 'secret123'},
                follow=True,
            )
            self.assertRedirects(resp, reverse(dash_name))
            self.assertContains(resp, expected_heading)

    def test_wrong_portal_login_is_rejected(self):
        resp = self.client.post(
            reverse('role_login', args=['librarian']),
            {'username': '1KT24IS042', 'password': 'secret123'},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Please use the Student Login portal.')

    def test_dashboard_access_redirects_other_roles(self):
        self.client.login(username='1KT24IS042', password='secret123')
        resp = self.client.get(reverse('staff_dashboard'))
        self.assertRedirects(resp, reverse('student_dashboard'))

    def test_role_registration_requires_invite_for_staff_and_open_for_student_usn(self):
        # Without env STAFF_INVITE_CODE or DB invite, static code is rejected
        bad_resp = self.client.post(
            reverse('role_register', args=['staff']),
            {
                'first_name': 'Nina',
                'username': 'staff_bad',
                'invite_code': 'STF-2026',
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='staff_bad').exists())

        # Weak password rejected
        with override_settings(STAFF_INVITE_CODE='CUSTOM-ENV-CODE'):
            weak_resp = self.client.post(
                reverse('role_register', args=['staff']),
                {
                    'first_name': 'Nina',
                    'username': 'staff_weak',
                    'invite_code': 'CUSTOM-ENV-CODE',
                    'password': 'password',
                    'confirm_password': 'password',
                },
            )
            self.assertEqual(weak_resp.status_code, 200)
            self.assertFalse(User.objects.filter(username='staff_weak').exists())

            ok_resp = self.client.post(
                reverse('role_register', args=['staff']),
                {
                    'first_name': 'Nina',
                    'username': 'staff_new',
                    'identifier': 'STF-99',
                    'invite_code': 'CUSTOM-ENV-CODE',
                    'password': 'StrongPass!92',
                    'confirm_password': 'StrongPass!92',
                },
                follow=True,
            )
            self.assertRedirects(ok_resp, reverse('staff_dashboard'))
            self.assertEqual(UserProfile.objects.get(user__username='staff_new').role, 'STAFF')

        self.client.post(reverse('role_logout'))
        stu_resp = self.client.post(
            reverse('role_register', args=['student']),
            {
                'first_name': 'Kiran',
                'identifier': '1kt24cs015',
                'department': 'CSE',
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
            follow=True,
        )
        self.assertRedirects(stu_resp, reverse('student_dashboard'))
        self.assertContains(stu_resp, 'USN: 1KT24CS015')
        self.assertIn('no-store', stu_resp.headers.get('Cache-Control', ''))

    def test_foreign_book_usd_to_inr_conversion_and_edit_delete(self):
        self.client.login(username='lib1', password='secret123')
        resp = self.client.post(
            reverse('book_list'),
            {
                'action': 'add_book',
                'title': 'Designing Data-Intensive Applications',
                'author': 'Martin Kleppmann',
                'isbn': '978-1-4493-7332-0',
                'category': self.cat.id,
                'genre': 'TECHNICAL',
                'total_copies': 4,
                'available_copies': 4,
                'is_foreign_book': 'on',
                'price_currency': 'USD',
                'original_price': '40.00',
                'usd_to_inr_rate': '85.00',
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        book = Book.objects.get(isbn='978-1-4493-7332-0')
        self.assertTrue(book.is_foreign_book)
        self.assertEqual(book.price_inr, Decimal('3400.00'))
        self.assertContains(resp, '₹3400.00')

        edit_resp = self.client.post(
            reverse('book_edit', args=[book.id]),
            {
                'title': 'Designing Data-Intensive Applications',
                'author': 'Martin Kleppmann',
                'isbn': '978-1-4493-7332-0',
                'category': self.cat.id,
                'genre': 'TECHNICAL',
                'total_copies': 5,
                'available_copies': 5,
                'is_foreign_book': 'on',
                'price_currency': 'USD',
                'original_price': '50.00',
                'usd_to_inr_rate': '86.00',
            },
            follow=True,
        )
        self.assertRedirects(edit_resp, reverse('book_list'))
        book.refresh_from_db()
        self.assertEqual(book.price_inr, Decimal('4300.00'))

        del_resp = self.client.post(reverse('book_delete', args=[book.id]), follow=True)
        self.assertRedirects(del_resp, reverse('book_list'))
        self.assertFalse(Book.objects.filter(pk=book.id).exists())

    def test_circulation_issue_renew_overdue_fine_and_return(self):
        book = Book.objects.create(
            title='Clean Code',
            author='Robert C. Martin',
            isbn='978-0-13-235088-4',
            category=self.cat,
            genre='TEXTBOOK',
            total_copies=2,
            available_copies=2,
        )
        self.client.login(username='staff1', password='secret123')
        due = date.today() + timedelta(days=7)
        issue_resp = self.client.post(
            reverse('circulation_desk'),
            {'student_usn': '1KT24IS042', 'book': book.id, 'due_date': due.isoformat()},
            follow=True,
        )
        self.assertRedirects(issue_resp, reverse('circulation_desk'))
        book.refresh_from_db()
        self.assertEqual(book.available_copies, 1)
        issue = BookIssue.objects.get(book=book, student=self.student)

        # Student renews active loan
        self.client.login(username='1KT24IS042', password='secret123')
        renew_resp = self.client.post(reverse('student_renew_book', args=[issue.id]), follow=True)
        self.assertRedirects(renew_resp, reverse('student_dashboard'))
        issue.refresh_from_db()
        self.assertEqual(issue.due_date, due + timedelta(days=7))

        # Simulate past due date -> sync_overdue_and_fines creates pending fine
        issue.due_date = date.today() - timedelta(days=3)
        issue.save(update_fields=['due_date'])
        sync_overdue_and_fines()
        issue.refresh_from_db()
        self.assertEqual(issue.status, 'OVERDUE')
        fine = Fine.objects.get(book_issue=issue)
        self.assertEqual(fine.overdue_days, 3)
        self.assertEqual(fine.fine_amount, Decimal('30.00'))

        # Staff returns book and marks fine paid
        self.client.login(username='staff1', password='secret123')
        self.client.post(reverse('return_book', args=[issue.id]))
        self.client.post(reverse('pay_fine', args=[fine.id]))
        issue.refresh_from_db()
        book.refresh_from_db()
        fine.refresh_from_db()
        self.assertEqual(issue.status, 'RETURNED')
        self.assertEqual(book.available_copies, 2)
        self.assertEqual(fine.payment_status, 'PAID')

    def test_student_request_and_staff_approve(self):
        book = Book.objects.create(
            title='Algorithms',
            author='CLRS',
            isbn='978-0-262-03384-8',
            category=self.cat,
            total_copies=2,
            available_copies=2,
        )
        self.client.login(username='1KT24IS042', password='secret123')
        self.client.post(reverse('student_request_book', args=[book.id]))
        req = BookRequest.objects.get(student=self.student, book=book)
        self.assertEqual(req.status, 'PENDING')

        self.client.login(username='staff1', password='secret123')
        self.client.post(reverse('process_book_request', args=[req.id, 'approve']))
        req.refresh_from_db()
        book.refresh_from_db()
        self.assertEqual(req.status, 'APPROVED')
        self.assertEqual(book.available_copies, 1)
        self.assertTrue(BookIssue.objects.filter(student=self.student, book=book, status='ISSUED').exists())

    def test_quarterly_book_audit_and_csv_reports(self):
        book = Book.objects.create(
            title='Operating Systems',
            author='Silberschatz',
            isbn='978-1-118-06333-0',
            category=self.cat,
            total_copies=10,
            available_copies=8,
        )
        self.client.login(username='lib1', password='secret123')
        audit_resp = self.client.post(
            reverse('book_audits'),
            {
                'audit_year': 2026,
                'quarter': 'Q4',
                'book': book.id,
                'expected_copies': 10,
                'verified_copies': 9,
                'damaged_copies': 1,
                'remarks': '1 copy missing from shelf B2',
            },
            follow=True,
        )
        self.assertEqual(audit_resp.status_code, 200)
        audit = BookAudit.objects.get(book=book, quarter='Q4', audit_year=2026)
        self.assertEqual(audit.missing_copies, 1)
        self.assertEqual(audit.status, 'DISCREPANCY')

        self.client.post(reverse('reports_center'), {'report_type': 'AUDITS'})
        self.assertTrue(ReportRecord.objects.filter(report_type='AUDITS').exists())

        csv_resp = self.client.get(reverse('export_report_csv', args=['AUDITS']))
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(b'Operating Systems', csv_resp.content)
        self.assertIn(b'Discrepancy Found', csv_resp.content)

    def test_librarian_creates_and_uses_custom_portal_invite_code(self):
        self.client.login(username='lib1', password='secret123')
        create_resp = self.client.post(
            reverse('member_directory'),
            {
                'action': 'create_invite',
                'role': 'STAFF',
                'code': '',
                'max_uses': 1,
            },
            follow=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        invite = PortalInviteCode.objects.get(role='STAFF')
        self.assertTrue(invite.code.startswith('STF-'))
        self.assertTrue(invite.is_active)

        # Register new staff with generated single-use code
        self.client.post(reverse('role_logout'))
        reg_resp = self.client.post(
            reverse('role_register', args=['staff']),
            {
                'first_name': 'Ravi',
                'username': 'staff_invited',
                'invite_code': invite.code.lower(),
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
            follow=True,
        )
        self.assertRedirects(reg_resp, reverse('staff_dashboard'))
        invite.refresh_from_db()
        self.assertEqual(invite.used_count, 1)
        self.assertFalse(invite.is_active)

        # Re-using exhausted single-use code must fail
        self.client.post(reverse('role_logout'))
        reuse_resp = self.client.post(
            reverse('role_register', args=['staff']),
            {
                'first_name': 'Second',
                'username': 'staff_second',
                'invite_code': invite.code,
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
        )
        self.assertEqual(reuse_resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='staff_second').exists())

    def test_first_librarian_bootstrap_and_csv_formula_sanitization(self):
        # Remove all librarians to simulate fresh live DB
        UserProfile.objects.filter(role='LIBRARIAN').delete()
        self.client.post(reverse('role_logout'))
        boot_resp = self.client.post(
            reverse('role_register', args=['librarian']),
            {
                'first_name': 'Chief',
                'username': 'chief_lib',
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
            follow=True,
        )
        self.assertRedirects(boot_resp, reverse('librarian_dashboard'))

        # Second librarian signup now requires invite code
        self.client.post(reverse('role_logout'))
        blocked = self.client.post(
            reverse('role_register', args=['librarian']),
            {
                'first_name': 'Other',
                'username': 'other_lib',
                'password': 'StrongPass!92',
                'confirm_password': 'StrongPass!92',
            },
        )
        self.assertEqual(blocked.status_code, 200)
        self.assertFalse(User.objects.filter(username='other_lib').exists())

        # Formula injection neutralization in CSV export
        self.client.login(username='chief_lib', password='StrongPass!92')
        Book.objects.create(
            title='=CMD|calc',
            author='Author',
            isbn='978-9-99-999999-9',
            category=self.cat,
        )
        csv_resp = self.client.get(reverse('export_report_csv', args=['BOOKS']))
        self.assertIn(b"'=CMD|calc", csv_resp.content)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_three_day_due_reminder_email_and_mobile_and_branch_recommendations(self):
        self.student.email = 'student@college.edu'
        self.student.save(update_fields=['email'])
        stu_profile = UserProfile.objects.get(user=self.student)
        stu_profile.phone = '9876543210'
        stu_profile.department = 'Information Science'
        stu_profile.save(update_fields=['phone', 'department'])

        tb = Book.objects.create(
            title='Data Structures & Information Systems',
            author='Author A',
            isbn='978-0-10-000001-1',
            category=self.cat,
            genre='TEXTBOOK',
            total_copies=3,
            available_copies=2,
        )
        Book.objects.create(
            title='IEEE Information Security Journal',
            author='IEEE',
            isbn='978-0-10-000002-2',
            category=self.cat,
            genre='JOURNAL',
            total_copies=2,
            available_copies=2,
        )
        Book.objects.create(
            title='GATE Computer & Information Science Guide',
            author='Prep Press',
            isbn='978-0-10-000003-3',
            category=self.cat,
            genre='COMPETITIVE',
            total_copies=4,
            available_copies=4,
        )

        # Due in 2 days -> triggers notification to email + mobile
        issue = BookIssue.objects.create(
            student=self.student,
            book=tb,
            due_date=date.today() + timedelta(days=2),
            status='ISSUED',
        )
        # Due in 10 days -> should NOT trigger yet
        far_issue = BookIssue.objects.create(
            student=self.student,
            book=tb,
            due_date=date.today() + timedelta(days=10),
            status='ISSUED',
        )

        sent = send_three_day_due_reminders()
        self.assertEqual(sent, 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('student@college.edu', mail.outbox[0].to)
        notif = DueNotification.objects.get(book_issue=issue)
        self.assertEqual(notif.channel, 'BOTH')
        self.assertEqual(notif.recipient_phone, '9876543210')
        self.assertFalse(DueNotification.objects.filter(book_issue=far_issue).exists())

        # Second run does not duplicate
        self.assertEqual(send_three_day_due_reminders(), 0)

        # Student dashboard displays reminders and branch-specific books, journals & competitive exams
        self.client.login(username='1KT24IS042', password='secret123')
        dash = self.client.get(reverse('student_dashboard'))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, 'Recommended For Your Branch (Information Science)')
        self.assertContains(dash, 'IEEE Information Security Journal')
        self.assertContains(dash, 'GATE Computer &amp; Information Science Guide')
        self.assertContains(dash, 'GATE (CS &amp; IT)')
        self.assertContains(dash, '9876543210')
        self.assertContains(dash, 'aria-label="Barcode 1KT24IS042"')

    def test_login_rate_limiting_and_pagination_and_wsgi(self):
        cache.clear()
        for _ in range(5):
            self.client.post(
                reverse('role_login', args=['staff']),
                {'username': 'staff1', 'password': 'wrong-password'},
            )
        locked_resp = self.client.post(
            reverse('role_login', args=['staff']),
            {'username': 'staff1', 'password': 'secret123'},
        )
        self.assertEqual(locked_resp.status_code, 200)
        self.assertContains(locked_resp, 'Too many failed login attempts')

        # Pagination on /books/ (17 books -> 2 pages)
        for idx in range(17):
            Book.objects.create(
                title=f'Book {idx:02d}',
                author='Author',
                isbn=f'978-1-00-000{idx:03d}-1',
                category=self.cat,
            )
        self.client.login(username='lib1', password='secret123')
        page1 = self.client.get(reverse('book_list'))
        self.assertContains(page1, 'Page 1 of 2')
        page2 = self.client.get(reverse('book_list') + '?page=2')
        self.assertContains(page2, 'Page 2 of 2')
        self.assertContains(page2, 'aria-label="Barcode 978-1-00-000000-1"')

        # WSGI app loads cleanly
        from library.wsgi import application
        self.assertIsNotNone(application)

    def test_code39_svg_encoding_and_scan_station(self):
        # Verify ISO/IEC 16388 Code 39 table integrity (9 elements: 3 wide, 6 narrow)
        for ch, pattern in CODE39_TABLE.items():
            self.assertEqual(len(pattern), 9, f'Bad length for {ch}')
            self.assertEqual(pattern.count('w'), 3, f'Bad wide count for {ch}')
            self.assertEqual(pattern.count('n'), 6, f'Bad narrow count for {ch}')

        svg = render_barcode_svg('1KT24IS042')
        self.assertIn('fill="#000000"', svg)
        self.assertIn('>1KT24IS042</text>', svg)

        # Verify ISO QR code structure (finders, timing, dark module, SVG quiet zone)
        qr_matrix = build_qr_matrix('USN:1KT24IS042 | Stu | General')
        n = len(qr_matrix)
        self.assertIn(n, (21, 25, 29, 33, 37))
        self.assertEqual(qr_matrix[0][:7], [1, 1, 1, 1, 1, 1, 1])
        self.assertEqual(qr_matrix[0][-7:], [1, 1, 1, 1, 1, 1, 1])
        self.assertEqual(qr_matrix[-7][:7], [1, 1, 1, 1, 1, 1, 1])
        self.assertEqual(qr_matrix[n - 8][8], 1)
        qr_svg = render_qr_svg('USN:1KT24IS042 | Stu | General')
        self.assertIn('shape-rendering="crispEdges"', qr_svg)

        book = Book.objects.create(
            title='Computer Networks',
            author='Tanenbaum',
            isbn='978-0-13-212695-3',
            category=self.cat,
            total_copies=3,
            available_copies=2,
        )
        BookIssue.objects.create(
            student=self.student,
            book=book,
            due_date=date.today() + timedelta(days=5),
            status='ISSUED',
        )

        # Student cannot access staff/librarian scan station
        self.client.login(username='1KT24IS042', password='secret123')
        self.assertRedirects(self.client.get(reverse('scan_lookup')), reverse('student_dashboard'))

        # Staff scans book ISBN (even without hyphens) and student USN (even with * delimiters)
        self.client.login(username='staff1', password='secret123')
        book_scan = self.client.get(reverse('scan_lookup') + '?code=9780132126953')
        self.assertEqual(book_scan.status_code, 200)
        self.assertContains(book_scan, 'Book ISBN Match')
        self.assertContains(book_scan, 'Computer Networks')
        self.assertContains(book_scan, '1KT24IS042')

        stu_scan = self.client.get(reverse('scan_lookup') + '?code=*1kt24is042*')
        self.assertEqual(stu_scan.status_code, 200)
        self.assertContains(stu_scan, 'Student USN Pass Match')
        self.assertContains(stu_scan, 'Computer Networks')

        qr_book_scan = self.client.get(reverse('scan_lookup') + '?code=ISBN:978-0-13-212695-3%20|%20Computer%20Networks')
        self.assertContains(qr_book_scan, 'Book ISBN Match')
        qr_stu_scan = self.client.get(reverse('scan_lookup') + '?code=USN:1KT24IS042%20|%20Stu%20|%20General')
        self.assertContains(qr_stu_scan, 'Student USN Pass Match')

        # Verify student QR payload embeds USN, PhNo, Books Issued, Due Date, and Fine
        stu_profile = UserProfile.objects.get(user=self.student)
        stu_profile.phone = '9876543210'
        stu_profile.save(update_fields=['phone'])
        issue = BookIssue.objects.get(student=self.student, book=book)
        Fine.objects.create(student=self.student, book_issue=issue, overdue_days=3, fine_amount=30)

        payload = stu_profile.qr_payload
        self.assertIn('USN:1KT24IS042', payload)
        self.assertIn('PH:9876543210', payload)
        self.assertIn('BOOKS:Computer Networks', payload)
        self.assertIn(f'DUE:{issue.due_date}', payload)
        self.assertIn('FINE:Rs.30.00', payload)
        self.assertIn('shape-rendering="crispEdges"', stu_profile.qr_svg)

        # Verify multi-block Version 7+ QR generation (e.g. 150+ bytes)
        long_payload = payload + '\nEXTRA:' + ('A' * 90)
        long_matrix = build_qr_matrix(long_payload)
        self.assertGreaterEqual(len(long_matrix), 45)

        # Multi-line QR payload resolves in /scan/
        from urllib.parse import quote
        multi_scan = self.client.get(reverse('scan_lookup') + '?code=' + quote(payload))
        self.assertContains(multi_scan, 'Student USN Pass Match')
