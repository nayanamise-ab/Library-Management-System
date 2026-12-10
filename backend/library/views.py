import csv
from datetime import date, timedelta
import re

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import (
    BookAuditForm,
    BookForm,
    BookIssueForm,
    CategoryForm,
    PortalInviteCodeForm,
    RoleLoginForm,
    RoleRegisterForm,
)
from .models import (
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
    current_quarter_and_year,
    ensure_default_categories,
    get_branch_recommendations,
    send_three_day_due_reminders,
    sync_overdue_and_fines,
)


ROLE_PORTALS = {
    'librarian': {
        'key': 'librarian',
        'role_code': 'LIBRARIAN',
        'allowed_roles': {'LIBRARIAN'},
        'label': 'Librarian',
        'title': 'Librarian Login',
        'subtitle': 'Full archive, catalogue, circulation, audits & reports access',
        'dashboard_url': 'librarian_dashboard',
        'login_template': 'login_librarian.html',
        'register_template': 'register_role.html',
        'id_label': 'Librarian ID',
        'theme': 'librarian',
    },
    'staff': {
        'key': 'staff',
        'role_code': 'STAFF',
        'allowed_roles': {'STAFF'},
        'label': 'Staff',
        'title': 'Staff Login',
        'subtitle': 'Front-desk circulation, stock checks & fine counter',
        'dashboard_url': 'staff_dashboard',
        'login_template': 'login_staff.html',
        'register_template': 'register_role.html',
        'id_label': 'Staff Employee ID',
        'theme': 'staff',
    },
    'student': {
        'key': 'student',
        'role_code': 'STUDENT',
        'allowed_roles': {'STUDENT'},
        'label': 'Student',
        'title': 'Student Login',
        'subtitle': 'Sign in with your USN (e.g. 1KT24IS042) to view books & due dates',
        'dashboard_url': 'student_dashboard',
        'login_template': 'login_student.html',
        'register_template': 'register_role.html',
        'id_label': 'Student USN (e.g. 1KT24IS042)',
        'theme': 'student',
    },
}


def _get_portal_or_404(portal_key: str) -> dict:
    portal = ROLE_PORTALS.get(portal_key)
    if portal is None:
        raise Http404('Unknown login portal.')
    return portal


def _dashboard_for_role(role: str) -> str:
    if role == 'LIBRARIAN':
        return 'librarian_dashboard'
    if role == 'STAFF':
        return 'staff_dashboard'
    return 'student_dashboard'


def _get_or_resolve_profile(user):
    profile = UserProfile.objects.filter(user=user).first()
    if profile is None and user.is_superuser:
        profile = UserProfile.objects.create(user=user, role='LIBRARIAN')
    return profile


def _require_role(request, allowed_roles: set):
    profile = _get_or_resolve_profile(request.user)
    if profile is None:
        logout(request)
        messages.error(request, 'Your account has no role profile configured.')
        return None, redirect('portal_select')
    if profile.role not in allowed_roles:
        messages.warning(
            request,
            f'Redirected to your {profile.get_role_display()} dashboard.',
        )
        return None, redirect(_dashboard_for_role(profile.role))
    return profile, None


@never_cache
def portal_select(request):
    if request.user.is_authenticated:
        profile = _get_or_resolve_profile(request.user)
        if profile is not None:
            return redirect(_dashboard_for_role(profile.role))
    return render(request, 'portal_select.html')


LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 600


def _client_ip(request) -> str:
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
    return forwarded or request.META.get('REMOTE_ADDR', 'unknown')


def _rate_keys(request, portal_key: str, login_input: str) -> list[str]:
    ip = _client_ip(request)
    ident = (login_input or '').strip().lower()
    keys = [f"lms:rl:ip:{portal_key}:{ip}"]
    if ident:
        keys.append(f"lms:rl:id:{portal_key}:{ident}")
    return keys


def _is_login_locked(request, portal_key: str, login_input: str) -> bool:
    return any(cache.get(k, 0) >= LOGIN_MAX_ATTEMPTS for k in _rate_keys(request, portal_key, login_input))


def _record_login_failure(request, portal_key: str, login_input: str) -> None:
    for key in _rate_keys(request, portal_key, login_input):
        attempts = cache.get(key, 0) + 1
        cache.set(key, attempts, LOGIN_LOCKOUT_SECONDS)


def _clear_login_failures(request, portal_key: str, login_input: str) -> None:
    for key in _rate_keys(request, portal_key, login_input):
        cache.delete(key)


def _paginate(request, queryset, per_page: int = 15):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get('page'))


@never_cache
def role_login(request, portal_key: str):
    portal = _get_portal_or_404(portal_key)

    if request.user.is_authenticated:
        profile = _get_or_resolve_profile(request.user)
        if profile is not None:
            return redirect(_dashboard_for_role(profile.role))

    if request.method == 'POST':
        form = RoleLoginForm(request.POST, portal_key=portal_key)
        if form.is_valid():
            login_input = form.cleaned_data['username'].strip()
            password = form.cleaned_data['password']

            if _is_login_locked(request, portal_key, login_input):
                form.add_error(
                    None,
                    'Too many failed login attempts. Please wait 10 minutes before trying again.',
                )
            else:
                auth_username = login_input
                if portal_key == 'student':
                    usn_profile = (
                        UserProfile.objects.select_related('user')
                        .filter(role='STUDENT', student_id__iexact=login_input)
                        .first()
                    )
                    if usn_profile is not None:
                        auth_username = usn_profile.user.username

                user = authenticate(request, username=auth_username, password=password)
                if user is None:
                    _record_login_failure(request, portal_key, login_input)
                    invalid_msg = (
                        'Invalid USN or password.'
                        if portal_key == 'student'
                        else 'Invalid username or password.'
                    )
                    form.add_error(None, invalid_msg)
                else:
                    profile = _get_or_resolve_profile(user)
                    if profile is None:
                        form.add_error(
                            None,
                            'No role profile is linked to this user. Please register through a portal.',
                        )
                    elif profile.role not in portal['allowed_roles']:
                        _record_login_failure(request, portal_key, login_input)
                        actual_label = profile.get_role_display()
                        form.add_error(
                            None,
                            f'This account is registered as {actual_label}. Please use the {actual_label} Login portal.',
                        )
                    else:
                        _clear_login_failures(request, portal_key, login_input)
                        login(request, user)
                        messages.success(request, f'Welcome back, {user.get_full_name() or user.username}!')
                        return redirect(portal['dashboard_url'])
    else:
        form = RoleLoginForm(portal_key=portal_key)

    return render(request, portal['login_template'], {'form': form, 'portal': portal})


@never_cache
def role_register(request, portal_key: str):
    portal = _get_portal_or_404(portal_key)

    if request.user.is_authenticated:
        profile = _get_or_resolve_profile(request.user)
        if profile is not None:
            return redirect(_dashboard_for_role(profile.role))

    has_librarian = UserProfile.objects.filter(role='LIBRARIAN').exists()
    require_invite = portal['role_code'] == 'STAFF' or (
        portal['role_code'] == 'LIBRARIAN' and has_librarian
    )

    if request.method == 'POST':
        form = RoleRegisterForm(
            request.POST,
            role_code=portal['role_code'],
            require_invite=require_invite,
        )
        if form.is_valid():
            with transaction.atomic():
                user = form.save(portal['role_code'])
            login(request, user)
            messages.success(
                request,
                f"{portal['label']} account created. Welcome, {user.get_full_name() or user.username}!",
            )
            return redirect(portal['dashboard_url'])
    else:
        form = RoleRegisterForm(
            role_code=portal['role_code'],
            require_invite=require_invite,
        )

    return render(request, portal['register_template'], {
        'form': form,
        'portal': portal,
        'require_invite': require_invite,
    })


@require_POST
def role_logout(request):
    logout(request)
    messages.info(request, 'You have been signed out.')
    return redirect('portal_select')


@never_cache
@login_required
def librarian_dashboard(request):
    profile, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    send_three_day_due_reminders()
    quarter, year = current_quarter_and_year()

    pending_fines = Fine.objects.filter(payment_status='PENDING')
    total_fine_amount = pending_fines.aggregate(total=Sum('fine_amount'))['total'] or 0
    copy_totals = Book.objects.aggregate(
        total_copies=Sum('total_copies'),
        available_copies=Sum('available_copies'),
    )
    audited_books_count = (
        BookAudit.objects.filter(audit_year=year, quarter=quarter)
        .values('book_id')
        .distinct()
        .count()
    )

    context = {
        'profile': profile,
        'total_books': Book.objects.count(),
        'total_copies': copy_totals['total_copies'] or 0,
        'available_copies': copy_totals['available_copies'] or 0,
        'foreign_books_count': Book.objects.filter(is_foreign_book=True).count(),
        'categories_count': Category.objects.count(),
        'total_students': UserProfile.objects.filter(role='STUDENT').count(),
        'total_staff': UserProfile.objects.filter(role='STAFF').count(),
        'issued_books': BookIssue.objects.filter(status='ISSUED').count(),
        'overdue_books': BookIssue.objects.filter(status='OVERDUE').count(),
        'pending_requests_count': BookRequest.objects.filter(status='PENDING').count(),
        'pending_fines': pending_fines.count(),
        'total_fine_amount': total_fine_amount,
        'current_quarter': quarter,
        'current_year': year,
        'audited_books_count': audited_books_count,
        'recent_books': Book.objects.select_related('category').order_by('-added_on')[:5],
        'recent_issues': BookIssue.objects.select_related('book', 'student', 'student__userprofile').order_by('-issue_date')[:6],
        'recent_reports': ReportRecord.objects.select_related('generated_by').order_by('-generated_at')[:4],
    }
    return render(request, 'librarian_dashboard.html', context)


@never_cache
@login_required
def staff_dashboard(request):
    profile, redirect_resp = _require_role(request, {'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    send_three_day_due_reminders()

    query = request.GET.get('q', '').strip()
    books_qs = Book.objects.select_related('category').order_by('title')
    if query:
        books_qs = books_qs.filter(
            Q(title__icontains=query)
            | Q(author__icontains=query)
            | Q(isbn__icontains=query)
            | Q(category__name__icontains=query)
            | Q(genre__icontains=query)
        )

    pending_fines_qs = Fine.objects.filter(payment_status='PENDING').select_related(
        'student', 'student__userprofile', 'book_issue__book'
    )
    total_fine_amount = pending_fines_qs.aggregate(total=Sum('fine_amount'))['total'] or 0

    context = {
        'profile': profile,
        'query': query,
        'total_books': Book.objects.count(),
        'available_books_count': Book.objects.filter(available_copies__gt=0).count(),
        'active_issues': BookIssue.objects.filter(status__in=['ISSUED', 'OVERDUE'])
        .select_related('book', 'student', 'student__userprofile')
        .order_by('due_date')[:8],
        'active_issues_count': BookIssue.objects.filter(status='ISSUED').count(),
        'overdue_count': BookIssue.objects.filter(status='OVERDUE').count(),
        'pending_requests_count': BookRequest.objects.filter(status='PENDING').count(),
        'low_stock_books': Book.objects.filter(available_copies__lte=2).order_by('available_copies', 'title')[:6],
        'pending_fines': pending_fines_qs.order_by('-created_on')[:5],
        'pending_fines_count': pending_fines_qs.count(),
        'total_fine_amount': total_fine_amount,
        'search_books': books_qs[:8],
    }
    return render(request, 'staff_dashboard.html', context)


@never_cache
@login_required
def student_dashboard(request):
    profile, redirect_resp = _require_role(request, {'STUDENT'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    send_three_day_due_reminders()

    my_issues = BookIssue.objects.filter(student=request.user).select_related(
        'book', 'book__category'
    ).order_by('-issue_date')
    due_soon_issues = my_issues.filter(
        status='ISSUED',
        due_date__gte=date.today(),
        due_date__lte=date.today() + timedelta(days=3),
    )
    my_notifications = DueNotification.objects.filter(student=request.user).select_related('book_issue__book')[:6]
    recommendations = get_branch_recommendations(profile.department)
    my_fines = Fine.objects.filter(student=request.user, payment_status='PENDING').select_related(
        'book_issue__book'
    )
    my_fine_total = my_fines.aggregate(total=Sum('fine_amount'))['total'] or 0
    my_requests = BookRequest.objects.filter(student=request.user).select_related('book').order_by('-requested_at')
    pending_book_ids = set(my_requests.filter(status='PENDING').values_list('book_id', flat=True))
    held_book_ids = set(
        my_issues.filter(status__in=['ISSUED', 'OVERDUE']).values_list('book_id', flat=True)
    )

    query = request.GET.get('q', '').strip()
    available_books = Book.objects.filter(available_copies__gt=0).select_related('category').order_by('-added_on')
    if query:
        available_books = available_books.filter(
            Q(title__icontains=query)
            | Q(author__icontains=query)
            | Q(category__name__icontains=query)
            | Q(genre__icontains=query)
        )

    context = {
        'profile': profile,
        'query': query,
        'my_issues': my_issues[:8],
        'my_active_count': my_issues.filter(status='ISSUED').count(),
        'my_overdue_count': my_issues.filter(status='OVERDUE').count(),
        'my_returned_count': my_issues.filter(status='RETURNED').count(),
        'my_fines': my_fines[:5],
        'my_fine_total': my_fine_total,
        'my_requests': my_requests[:5],
        'pending_book_ids': pending_book_ids,
        'held_book_ids': held_book_ids,
        'available_books': available_books[:8],
        'total_catalogue_books': Book.objects.count(),
        'due_soon_issues': due_soon_issues,
        'my_notifications': my_notifications,
        'recommendations': recommendations,
    }
    return render(request, 'student_dashboard.html', context)


@login_required
@require_POST
def student_update_contact(request):
    profile, redirect_resp = _require_role(request, {'STUDENT'})
    if redirect_resp is not None:
        return redirect_resp

    email = request.POST.get('email', '').strip()
    phone = request.POST.get('phone', '').strip()[:15]
    department = request.POST.get('department', '').strip()[:100]

    request.user.email = email
    request.user.save(update_fields=['email'])
    profile.phone = phone
    profile.department = department
    profile.save(update_fields=['phone', 'department'])
    messages.success(request, 'Updated your email, mobile number & branch recommendations.')
    return redirect('student_dashboard')


@login_required
@require_POST
def student_request_book(request, book_id: int):
    _, redirect_resp = _require_role(request, {'STUDENT'})
    if redirect_resp is not None:
        return redirect_resp

    book = get_object_or_404(Book, pk=book_id)
    if book.available_copies < 1:
        messages.error(request, f'"{book.title}" currently has no available copies.')
    elif BookIssue.objects.filter(student=request.user, book=book, status__in=['ISSUED', 'OVERDUE']).exists():
        messages.warning(request, f'You already have "{book.title}" checked out.')
    elif BookRequest.objects.filter(student=request.user, book=book, status='PENDING').exists():
        messages.info(request, f'You already have a pending request for "{book.title}".')
    else:
        BookRequest.objects.create(student=request.user, book=book, status='PENDING')
        messages.success(request, f'Request submitted for "{book.title}". Staff will approve it at the desk.')
    return redirect('student_dashboard')


@login_required
@require_POST
def student_renew_book(request, issue_id: int):
    _, redirect_resp = _require_role(request, {'STUDENT'})
    if redirect_resp is not None:
        return redirect_resp

    issue = get_object_or_404(BookIssue, pk=issue_id, student=request.user)
    if issue.status == 'RETURNED':
        messages.warning(request, 'Returned books cannot be renewed.')
    elif issue.status == 'OVERDUE' or issue.due_date < date.today():
        messages.error(request, 'Overdue books cannot be renewed online. Please visit the circulation desk.')
    else:
        issue.due_date = issue.due_date + timedelta(days=7)
        issue.save(update_fields=['due_date'])
        messages.success(request, f'Renewed "{issue.book.title}". New due date: {issue.due_date}.')
    return redirect('student_dashboard')


@never_cache
@login_required
def book_list(request):
    profile, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    ensure_default_categories()

    form = BookForm()
    category_form = CategoryForm()

    if request.method == 'POST':
        action = request.POST.get('action', 'add_book')
        if action == 'add_category':
            category_form = CategoryForm(request.POST)
            if category_form.is_valid():
                cat = category_form.save()
                messages.success(request, f'Category "{cat.name}" added!')
                return redirect('book_list')
        else:
            form = BookForm(request.POST)
            if form.is_valid():
                book = form.save()
                msg = f'Book "{book.title}" added! Price in INR: ₹{book.price_inr}'
                messages.success(request, msg)
                return redirect('book_list')

    books = _paginate(request, Book.objects.select_related('category').order_by('-id'))
    categories = Category.objects.order_by('name')
    dashboard_url = 'staff_dashboard' if profile.role == 'STAFF' else 'librarian_dashboard'

    return render(request, 'books.html', {
        'form': form,
        'category_form': category_form,
        'books': books,
        'categories': categories,
        'dashboard_url': dashboard_url,
    })


@never_cache
@login_required
def book_edit(request, book_id: int):
    profile, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    book = get_object_or_404(Book, pk=book_id)
    if request.method == 'POST':
        form = BookForm(request.POST, instance=book)
        if form.is_valid():
            updated = form.save()
            messages.success(request, f'Updated "{updated.title}" (INR price: ₹{updated.price_inr}).')
            return redirect('book_list')
    else:
        form = BookForm(instance=book)

    dashboard_url = 'staff_dashboard' if profile.role == 'STAFF' else 'librarian_dashboard'
    return render(request, 'book_edit.html', {
        'form': form,
        'book': book,
        'dashboard_url': dashboard_url,
    })


@login_required
@require_POST
def book_delete(request, book_id: int):
    _, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    book = get_object_or_404(Book, pk=book_id)
    if BookIssue.objects.filter(book=book, status__in=['ISSUED', 'OVERDUE']).exists():
        messages.error(request, f'Cannot delete "{book.title}" while copies are currently issued.')
    else:
        title = book.title
        book.delete()
        messages.success(request, f'Deleted book "{title}".')
    return redirect('book_list')


@never_cache
@login_required
def circulation_desk(request):
    profile, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    send_three_day_due_reminders()

    if request.method == 'POST':
        form = BookIssueForm(request.POST)
        if form.is_valid():
            book = form.cleaned_data['book']
            due_date = form.cleaned_data['due_date']
            student_user = form.student_user
            with transaction.atomic():
                locked_book = Book.objects.select_for_update().get(pk=book.pk)
                if locked_book.available_copies < 1:
                    form.add_error('book', 'No available copies left for this book.')
                else:
                    locked_book.available_copies = F('available_copies') - 1
                    locked_book.save(update_fields=['available_copies'])
                    BookIssue.objects.create(
                        student=student_user,
                        book=locked_book,
                        due_date=due_date,
                        status='ISSUED',
                    )
                    messages.success(
                        request,
                        f'Issued "{locked_book.title}" to {form.cleaned_data["student_usn"]} (due {due_date}).',
                    )
                    return redirect('circulation_desk')
    else:
        form = BookIssueForm()

    active_issues = _paginate(
        request,
        BookIssue.objects.filter(status__in=['ISSUED', 'OVERDUE'])
        .select_related('book', 'student', 'student__userprofile')
        .order_by('due_date'),
    )
    pending_requests = (
        BookRequest.objects.filter(status='PENDING')
        .select_related('book', 'student', 'student__userprofile')
        .order_by('requested_at')
    )
    pending_fines = (
        Fine.objects.filter(payment_status='PENDING')
        .select_related('student', 'student__userprofile', 'book_issue__book')
        .order_by('-created_on')
    )
    students = _paginate(
        request,
        UserProfile.objects.filter(role='STUDENT').select_related('user').order_by('student_id'),
    )
    recent_notifications = DueNotification.objects.select_related(
        'student', 'student__userprofile', 'book_issue__book'
    )[:12]
    dashboard_url = 'staff_dashboard' if profile.role == 'STAFF' else 'librarian_dashboard'

    return render(request, 'circulation.html', {
        'form': form,
        'active_issues': active_issues,
        'pending_requests': pending_requests,
        'pending_fines': pending_fines,
        'students': students,
        'recent_notifications': recent_notifications,
        'dashboard_url': dashboard_url,
    })


@never_cache
@login_required
def scan_lookup(request):
    """Smart Code 39 barcode lookup station for Book ISBNs and Student USNs."""
    profile, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    raw_code = request.GET.get('code', '').strip().strip('*').strip()
    if raw_code.upper().startswith(('USN:', 'ISBN:')):
        first_line = raw_code.splitlines()[0]
        raw_code = first_line.split(':', 1)[1].split('|', 1)[0].strip()
    elif 'code=' in raw_code:
        match = re.search(r'[?&]code=([^&]+)', raw_code)
        if match:
            raw_code = match.group(1).strip().strip('*')

    matched_book = None
    book_borrowers = []
    matched_student = None
    student_issues = []
    student_fines = []
    available_books = []
    match_type = None

    if raw_code:
        matched_book = Book.objects.select_related('category').filter(isbn__iexact=raw_code).first()
        if matched_book is None:
            compact = raw_code.replace('-', '').upper()
            for candidate in Book.objects.select_related('category').all():
                if candidate.isbn.replace('-', '').upper() == compact:
                    matched_book = candidate
                    break

        if matched_book is not None:
            match_type = 'book'
            book_borrowers = (
                BookIssue.objects.filter(book=matched_book, status__in=['ISSUED', 'OVERDUE'])
                .select_related('student', 'student__userprofile')
                .order_by('due_date')
            )
        else:
            matched_student = (
                UserProfile.objects.select_related('user')
                .filter(role='STUDENT')
                .filter(Q(student_id__iexact=raw_code) | Q(user__username__iexact=raw_code))
                .first()
            )
            if matched_student is not None:
                match_type = 'student'
                student_issues = (
                    BookIssue.objects.filter(student=matched_student.user)
                    .select_related('book')
                    .order_by('-issue_date')[:15]
                )
                student_fines = (
                    Fine.objects.filter(student=matched_student.user, payment_status='PENDING')
                    .select_related('book_issue__book')
                )
                available_books = Book.objects.filter(available_copies__gt=0).order_by('title')
            else:
                match_type = 'not_found'

    dashboard_url = 'staff_dashboard' if profile.role == 'STAFF' else 'librarian_dashboard'
    return render(request, 'scan.html', {
        'code': raw_code,
        'match_type': match_type,
        'matched_book': matched_book,
        'book_borrowers': book_borrowers,
        'matched_student': matched_student,
        'student_issues': student_issues,
        'student_fines': student_fines,
        'available_books': available_books,
        'default_due_date': (date.today() + timedelta(days=14)).isoformat(),
        'dashboard_url': dashboard_url,
    })


@login_required
@require_POST
def trigger_due_reminders(request):
    _, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    sent_count = send_three_day_due_reminders()
    messages.success(request, f'Checked 3-day due window: dispatched {sent_count} new reminder(s).')
    return redirect('circulation_desk')


@login_required
@require_POST
def return_book(request, issue_id: int):
    _, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()

    with transaction.atomic():
        issue = get_object_or_404(BookIssue.objects.select_for_update(), pk=issue_id)
        if issue.status == 'RETURNED':
            messages.info(request, f'"{issue.book.title}" was already returned.')
            return redirect('circulation_desk')

        book = Book.objects.select_for_update().get(pk=issue.book_id)
        if book.available_copies < book.total_copies:
            book.available_copies = F('available_copies') + 1
            book.save(update_fields=['available_copies'])

        issue.return_date = date.today()
        issue.status = 'RETURNED'
        issue.save(update_fields=['return_date', 'status'])

    messages.success(request, f'Marked "{issue.book.title}" as returned.')
    return redirect('circulation_desk')


@login_required
@require_POST
def process_book_request(request, request_id: int, decision: str):
    _, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    req_obj = get_object_or_404(BookRequest, pk=request_id)
    if req_obj.status != 'PENDING':
        messages.info(request, 'This request has already been processed.')
        return redirect('circulation_desk')

    if decision == 'approve':
        with transaction.atomic():
            book = Book.objects.select_for_update().get(pk=req_obj.book_id)
            if book.available_copies < 1:
                messages.error(request, f'No available copies left for "{book.title}".')
                return redirect('circulation_desk')
            book.available_copies = F('available_copies') - 1
            book.save(update_fields=['available_copies'])
            BookIssue.objects.create(
                student=req_obj.student,
                book=book,
                due_date=date.today() + timedelta(days=14),
                status='ISSUED',
            )
            req_obj.status = 'APPROVED'
            req_obj.processed_by = request.user
            req_obj.save(update_fields=['status', 'processed_by'])
        messages.success(request, f'Approved request and issued "{req_obj.book.title}".')
    elif decision == 'reject':
        req_obj.status = 'REJECTED'
        req_obj.processed_by = request.user
        req_obj.save(update_fields=['status', 'processed_by'])
        messages.info(request, f'Rejected request for "{req_obj.book.title}".')
    else:
        raise Http404('Invalid request decision.')

    return redirect('circulation_desk')


@login_required
@require_POST
def pay_fine(request, fine_id: int):
    _, redirect_resp = _require_role(request, {'LIBRARIAN', 'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

    fine = get_object_or_404(Fine, pk=fine_id)
    if fine.payment_status != 'PAID':
        fine.payment_status = 'PAID'
        fine.payment_date = date.today()
        fine.save(update_fields=['payment_status', 'payment_date'])
        messages.success(request, f'Collected ₹{fine.fine_amount} fine from {fine.student.username}.')
    return redirect('circulation_desk')


@never_cache
@login_required
def book_audits(request):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    default_quarter, default_year = current_quarter_and_year()
    selected_quarter = request.GET.get('quarter', default_quarter)
    if selected_quarter not in {'Q1', 'Q2', 'Q3', 'Q4'}:
        selected_quarter = default_quarter
    try:
        selected_year = int(request.GET.get('year', default_year))
    except ValueError:
        selected_year = default_year

    if request.method == 'POST':
        form = BookAuditForm(request.POST)
        if form.is_valid():
            audit = form.save(commit=False)
            audit.audited_by = request.user
            audit.save()
            messages.success(
                request,
                f'Recorded {audit.quarter} {audit.audit_year} audit for "{audit.book.title}" ({audit.get_status_display()}).',
            )
            return redirect(f"{request.path}?quarter={audit.quarter}&year={audit.audit_year}")
    else:
        form = BookAuditForm(initial={'quarter': selected_quarter, 'audit_year': selected_year})

    audits_qs = (
        BookAudit.objects.filter(quarter=selected_quarter, audit_year=selected_year)
        .select_related('book', 'audited_by')
    )
    audited_book_ids = set(audits_qs.values_list('book_id', flat=True))
    unaudited_books = Book.objects.exclude(id__in=audited_book_ids).order_by('title')
    all_books = Book.objects.order_by('title')
    audits = _paginate(request, audits_qs)

    return render(request, 'audits.html', {
        'form': form,
        'audits': audits,
        'unaudited_books': unaudited_books,
        'all_books': all_books,
        'selected_quarter': selected_quarter,
        'selected_year': selected_year,
        'total_books_count': all_books.count(),
        'audited_count': len(audited_book_ids),
        'discrepancy_count': audits_qs.filter(status='DISCREPANCY').count(),
    })


@never_cache
@login_required
def reports_center(request):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()

    if request.method == 'POST':
        report_type = request.POST.get('report_type', 'BOOKS')
        valid_types = dict(ReportRecord.REPORT_TYPES)
        if report_type in valid_types:
            title = f"{valid_types[report_type]} — {date.today()}"
            ReportRecord.objects.create(
                title=title,
                report_type=report_type,
                generated_by=request.user,
                description=f'Generated from Librarian Reports Center on {date.today()}',
            )
            messages.success(request, f'Report "{title}" generated.')
            return redirect('reports_center')

    reports = ReportRecord.objects.select_related('generated_by').order_by('-generated_at')[:15]
    return render(request, 'reports.html', {
        'reports': reports,
        'report_types': ReportRecord.REPORT_TYPES,
    })


def _safe_csv_cell(val) -> str:
    text = '' if val is None else str(val)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


def _safe_csv_row(values) -> list[str]:
    return [_safe_csv_cell(v) for v in values]


@never_cache
@login_required
def export_report_csv(request, report_type: str):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    sync_overdue_and_fines()
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="library_{report_type.lower()}_report.csv"'
    writer = csv.writer(response)

    if report_type == 'BOOKS':
        writer.writerow(['Title', 'Author', 'ISBN', 'Category', 'Genre', 'Foreign', 'Currency', 'Original Price', 'Price (INR)', 'Total', 'Available'])
        for b in Book.objects.select_related('category').order_by('title'):
            writer.writerow(_safe_csv_row([
                b.title, b.author, b.isbn,
                b.category.name if b.category else '',
                b.get_genre_display(),
                'Yes' if b.is_foreign_book else 'No',
                b.price_currency, b.original_price, b.price_inr,
                b.total_copies, b.available_copies,
            ]))
    elif report_type in {'ISSUED', 'RETURNED'}:
        status_filter = ['ISSUED', 'OVERDUE'] if report_type == 'ISSUED' else ['RETURNED']
        writer.writerow(['Book', 'Student USN', 'Student Name', 'Issue Date', 'Due Date', 'Return Date', 'Status'])
        for i in BookIssue.objects.filter(status__in=status_filter).select_related('book', 'student', 'student__userprofile'):
            prof = getattr(i.student, 'userprofile', None)
            writer.writerow(_safe_csv_row([
                i.book.title,
                prof.student_id if prof else i.student.username,
                i.student.get_full_name() or i.student.username,
                i.issue_date, i.due_date, i.return_date or '', i.status,
            ]))
    elif report_type == 'FINES':
        writer.writerow(['Student', 'Book', 'Overdue Days', 'Fine (INR)', 'Status', 'Payment Date'])
        for f in Fine.objects.select_related('student', 'book_issue__book'):
            writer.writerow(_safe_csv_row([
                f.student.username, f.book_issue.book.title,
                f.overdue_days, f.fine_amount, f.payment_status, f.payment_date or '',
            ]))
    elif report_type == 'STUDENTS':
        writer.writerow(['USN', 'Name', 'Department', 'Email', 'Phone'])
        for p in UserProfile.objects.filter(role='STUDENT').select_related('user').order_by('student_id'):
            writer.writerow(_safe_csv_row([p.student_id, p.user.get_full_name() or p.user.username, p.department, p.user.email, p.phone]))
    elif report_type == 'AUDITS':
        writer.writerow(['Year', 'Quarter', 'Book', 'Expected', 'Verified', 'Missing', 'Damaged', 'Status', 'Remarks'])
        for a in BookAudit.objects.select_related('book'):
            writer.writerow(_safe_csv_row([
                a.audit_year, a.quarter, a.book.title,
                a.expected_copies, a.verified_copies, a.missing_copies, a.damaged_copies,
                a.get_status_display(), a.remarks,
            ]))
    else:
        raise Http404('Unknown report type.')

    return response


@never_cache
@login_required
def member_directory(request):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    form = RoleRegisterForm(role_code='STAFF', require_invite=False)
    invite_form = PortalInviteCodeForm()

    if request.method == 'POST':
        action = request.POST.get('action', 'create_member')
        if action == 'create_invite':
            invite_form = PortalInviteCodeForm(request.POST)
            if invite_form.is_valid():
                invite = invite_form.save(commit=False)
                invite.created_by = request.user
                invite.save()
                messages.success(
                    request,
                    f'Created {invite.get_role_display()} invite code: {invite.code}',
                )
                return redirect('member_directory')
        else:
            target_role = request.POST.get('role_code', 'STAFF')
            if target_role not in {'STAFF', 'LIBRARIAN'}:
                target_role = 'STAFF'
            form = RoleRegisterForm(request.POST, role_code=target_role, require_invite=False)
            if form.is_valid():
                user = form.save(target_role)
                messages.success(request, f'Created {target_role.title()} account "{user.username}".')
                return redirect('member_directory')

    students = _paginate(
        request,
        UserProfile.objects.filter(role='STUDENT').select_related('user').order_by('student_id'),
    )
    staff_members = UserProfile.objects.filter(role__in=['STAFF', 'LIBRARIAN']).select_related('user').order_by('role', 'user__username')
    invite_codes = PortalInviteCode.objects.select_related('created_by').all()[:25]
    return render(request, 'members.html', {
        'form': form,
        'invite_form': invite_form,
        'invite_codes': invite_codes,
        'students': students,
        'staff_members': staff_members,
    })


@login_required
@require_POST
def toggle_invite_code(request, invite_id: int):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    invite = get_object_or_404(PortalInviteCode, pk=invite_id)
    invite.is_active = not invite.is_active
    invite.save(update_fields=['is_active'])
    state = 'activated' if invite.is_active else 'revoked'
    messages.info(request, f'Invite code {invite.code} {state}.')
    return redirect('member_directory')


@login_required
@require_POST
def delete_invite_code(request, invite_id: int):
    _, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    invite = get_object_or_404(PortalInviteCode, pk=invite_id)
    code_str = invite.code
    invite.delete()
    messages.success(request, f'Deleted invite code {code_str}.')
    return redirect('member_directory')
