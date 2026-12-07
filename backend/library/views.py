from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import redirect, render

from .forms import BookForm, CategoryForm, RoleLoginForm, RoleRegisterForm
from .models import (
    Book,
    BookIssue,
    Category,
    Fine,
    ReportRecord,
    UserProfile,
    ensure_default_categories,
)


ROLE_PORTALS = {
    'librarian': {
        'key': 'librarian',
        'role_code': 'LIBRARIAN',
        'allowed_roles': {'LIBRARIAN'},
        'label': 'Librarian',
        'title': 'Librarian Login',
        'subtitle': 'Full archive, catalogue, circulation & governance access',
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
        'subtitle': 'Browse books, track due dates & check reading status',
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


def portal_select(request):
    if request.user.is_authenticated:
        profile = _get_or_resolve_profile(request.user)
        if profile is not None:
            return redirect(_dashboard_for_role(profile.role))
    return render(request, 'portal_select.html')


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
                    actual_label = profile.get_role_display()
                    form.add_error(
                        None,
                        f'This account is registered as {actual_label}. Please use the {actual_label} Login portal.',
                    )
                else:
                    login(request, user)
                    messages.success(request, f'Welcome back, {user.get_full_name() or user.username}!')
                    return redirect(portal['dashboard_url'])
    else:
        form = RoleLoginForm(portal_key=portal_key)

    return render(request, portal['login_template'], {'form': form, 'portal': portal})


def role_register(request, portal_key: str):
    portal = _get_portal_or_404(portal_key)

    if request.user.is_authenticated:
        profile = _get_or_resolve_profile(request.user)
        if profile is not None:
            return redirect(_dashboard_for_role(profile.role))

    if request.method == 'POST':
        form = RoleRegisterForm(request.POST, role_code=portal['role_code'])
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
        form = RoleRegisterForm(role_code=portal['role_code'])

    return render(request, portal['register_template'], {'form': form, 'portal': portal})


def role_logout(request):
    logout(request)
    messages.info(request, 'You have been signed out.')
    return redirect('portal_select')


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


@login_required
def librarian_dashboard(request):
    profile, redirect_resp = _require_role(request, {'LIBRARIAN'})
    if redirect_resp is not None:
        return redirect_resp

    pending_fines = Fine.objects.filter(payment_status='PENDING')
    total_fine_amount = pending_fines.aggregate(total=Sum('fine_amount'))['total'] or 0
    copy_totals = Book.objects.aggregate(
        total_copies=Sum('total_copies'),
        available_copies=Sum('available_copies'),
    )

    context = {
        'profile': profile,
        'total_books': Book.objects.count(),
        'total_copies': copy_totals['total_copies'] or 0,
        'available_copies': copy_totals['available_copies'] or 0,
        'categories_count': Category.objects.count(),
        'total_students': UserProfile.objects.filter(role='STUDENT').count(),
        'total_staff': UserProfile.objects.filter(role='STAFF').count(),
        'issued_books': BookIssue.objects.filter(status='ISSUED').count(),
        'overdue_books': BookIssue.objects.filter(status='OVERDUE').count(),
        'pending_fines': pending_fines.count(),
        'total_fine_amount': total_fine_amount,
        'recent_books': Book.objects.select_related('category').order_by('-added_on')[:5],
        'recent_issues': BookIssue.objects.select_related('book', 'student').order_by('-issue_date')[:6],
        'recent_reports': ReportRecord.objects.select_related('generated_by').order_by('-generated_at')[:4],
    }
    return render(request, 'librarian_dashboard.html', context)


@login_required
def staff_dashboard(request):
    profile, redirect_resp = _require_role(request, {'STAFF'})
    if redirect_resp is not None:
        return redirect_resp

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

    pending_fines_qs = Fine.objects.filter(payment_status='PENDING').select_related('student', 'book_issue__book')
    total_fine_amount = pending_fines_qs.aggregate(total=Sum('fine_amount'))['total'] or 0

    context = {
        'profile': profile,
        'query': query,
        'total_books': Book.objects.count(),
        'available_books_count': Book.objects.filter(available_copies__gt=0).count(),
        'active_issues': BookIssue.objects.filter(status__in=['ISSUED', 'OVERDUE']).select_related('book', 'student').order_by('due_date')[:8],
        'active_issues_count': BookIssue.objects.filter(status='ISSUED').count(),
        'overdue_count': BookIssue.objects.filter(status='OVERDUE').count(),
        'low_stock_books': Book.objects.filter(available_copies__lte=2).order_by('available_copies', 'title')[:6],
        'pending_fines': pending_fines_qs.order_by('-created_on')[:5],
        'pending_fines_count': pending_fines_qs.count(),
        'total_fine_amount': total_fine_amount,
        'search_books': books_qs[:8],
    }
    return render(request, 'staff_dashboard.html', context)


@login_required
def student_dashboard(request):
    profile, redirect_resp = _require_role(request, {'STUDENT'})
    if redirect_resp is not None:
        return redirect_resp

    my_issues = BookIssue.objects.filter(student=request.user).select_related('book', 'book__category').order_by('-issue_date')
    my_fines = Fine.objects.filter(student=request.user, payment_status='PENDING').select_related('book_issue__book')
    my_fine_total = my_fines.aggregate(total=Sum('fine_amount'))['total'] or 0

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
        'available_books': available_books[:8],
        'total_catalogue_books': Book.objects.count(),
    }
    return render(request, 'student_dashboard.html', context)


@login_required
def book_list(request):
    profile = UserProfile.objects.filter(user=request.user).first()
    if profile and profile.role == 'STUDENT':
        messages.warning(request, 'Only Librarians and Staff can manage book inventory.')
        return redirect('student_dashboard')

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
                form.save()
                messages.success(request, 'Book added successfully!')
                return redirect('book_list')

    books = Book.objects.select_related('category').order_by('-id')
    categories = Category.objects.order_by('name')
    dashboard_url = 'staff_dashboard' if (profile and profile.role == 'STAFF') else 'librarian_dashboard'

    return render(request, 'books.html', {
        'form': form,
        'category_form': category_form,
        'books': books,
        'categories': categories,
        'dashboard_url': dashboard_url,
    })

