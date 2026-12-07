from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from library.models import Book, Category, UserProfile


class ThreePortalAuthTests(TestCase):
    def setUp(self):
        self.librarian = User.objects.create_user(username='lib1', password='secret123', first_name='Lib')
        UserProfile.objects.create(user=self.librarian, role='LIBRARIAN', staff_id='LIB-1')

        self.staff = User.objects.create_user(username='staff1', password='secret123', first_name='Staff')
        UserProfile.objects.create(user=self.staff, role='STAFF', staff_id='STF-1')

        self.student = User.objects.create_user(username='1KT24IS042', password='secret123', first_name='Stu')
        UserProfile.objects.create(user=self.student, role='STUDENT', student_id='1KT24IS042')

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
            self.client.logout()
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

    def test_student_registration_with_usn_only_and_case_insensitive_login(self):
        resp = self.client.post(
            reverse('role_register', args=['student']),
            {
                'first_name': 'Kiran',
                'last_name': 'Rao',
                'email': 'kiran@library.local',
                'identifier': '1kt24cs015',
                'department': 'CSE',
                'phone': '9888888888',
                'password': 'password123',
                'confirm_password': 'password123',
            },
            follow=True,
        )
        self.assertRedirects(resp, reverse('student_dashboard'))
        self.assertContains(resp, 'USN: 1KT24CS015')
        profile = UserProfile.objects.get(student_id='1KT24CS015')
        self.assertEqual(profile.user.username, '1KT24CS015')

        # Logout and log back in with uppercase USN
        self.client.logout()
        login_resp = self.client.post(
            reverse('role_login', args=['student']),
            {'username': '1KT24CS015', 'password': 'password123'},
            follow=True,
        )
        self.assertRedirects(login_resp, reverse('student_dashboard'))

    def test_books_page_provides_categories_and_genre_options(self):
        self.client.login(username='lib1', password='secret123')
        resp = self.client.get(reverse('book_list'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Computer Science &amp; IT')
        self.assertContains(resp, 'Journal / Periodical')

        # Add a custom category
        cat_resp = self.client.post(
            reverse('book_list'),
            {'action': 'add_category', 'name': 'Cloud Computing', 'description': 'Distributed systems'},
            follow=True,
        )
        self.assertEqual(cat_resp.status_code, 200)
        cat = Category.objects.get(name='Cloud Computing')

        # Add a book using the category and genre
        book_resp = self.client.post(
            reverse('book_list'),
            {
                'action': 'add_book',
                'title': 'IEEE Cloud Systems Review',
                'author': 'Dr. A. Mehta',
                'isbn': '978-0-123456-78-9',
                'category': cat.id,
                'genre': 'JOURNAL',
                'total_copies': 5,
                'available_copies': 5,
            },
            follow=True,
        )
        self.assertEqual(book_resp.status_code, 200)
        book = Book.objects.get(isbn='978-0-123456-78-9')
        self.assertEqual(book.category, cat)
        self.assertEqual(book.genre, 'JOURNAL')
        self.assertContains(book_resp, 'Journal / Periodical')

    def test_role_registration_creates_profile_and_logs_in(self):
        resp = self.client.post(
            reverse('role_register', args=['staff']),
            {
                'first_name': 'Nina',
                'last_name': 'Patel',
                'username': 'staff_new',
                'email': 'nina@library.local',
                'identifier': 'STF-99',
                'department': 'Desk',
                'phone': '9999999999',
                'password': 'password123',
                'confirm_password': 'password123',
            },
            follow=True,
        )
        self.assertRedirects(resp, reverse('staff_dashboard'))
        profile = UserProfile.objects.get(user__username='staff_new')
        self.assertEqual(profile.role, 'STAFF')
        self.assertEqual(profile.staff_id, 'STF-99')

