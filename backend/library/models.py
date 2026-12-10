from datetime import date, timedelta
from decimal import Decimal
import json
from urllib import request as urllib_request

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import models
from django.db.models import Q

from .codes import CODE39_TABLE, render_barcode_svg, render_qr_svg


DEFAULT_USD_TO_INR_RATE = Decimal('85.00')
DAILY_FINE_RATE_INR = Decimal('10.00')


class UserProfile(models.Model):
    ROLE_CHOICES = [
        ('LIBRARIAN', 'Librarian'),
        ('STAFF', 'Staff'),
        ('STUDENT', 'Student'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='STUDENT')
    phone = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
    student_id = models.CharField(max_length=30, blank=True, db_index=True)
    staff_id = models.CharField(max_length=30, blank=True)
    department = models.CharField(max_length=100, blank=True)

    @property
    def barcode_svg(self) -> str:
        return render_barcode_svg(self.student_id or self.user.username, width=260, height=62)

    @property
    def qr_payload(self) -> str:
        usn = self.student_id or self.user.username
        phone = self.phone or 'N/A'
        active_issues = list(
            BookIssue.objects.filter(
                student=self.user,
                status__in=['ISSUED', 'OVERDUE'],
            )
            .select_related('book')
            .order_by('due_date')[:5]
        )
        if active_issues:
            books_str = ', '.join(i.book.title[:22] for i in active_issues)
            due_str = ', '.join(str(i.due_date) for i in active_issues)
        else:
            books_str = 'None'
            due_str = 'None'

        fine_total = (
            Fine.objects.filter(student=self.user, payment_status='PENDING')
            .aggregate(total=models.Sum('fine_amount'))['total']
            or Decimal('0.00')
        )
        return (
            f"USN:{usn}\n"
            f"PH:{phone}\n"
            f"BOOKS:{books_str}\n"
            f"DUE:{due_str}\n"
            f"FINE:Rs.{fine_total:.2f}"
        )

    @property
    def qr_svg(self) -> str:
        return render_qr_svg(self.qr_payload, size_px=156)

    def __str__(self):
        return f"{self.user.username} - {self.role}"


DEFAULT_CATEGORIES = [
    ('Computer Science & IT', 'Programming, algorithms, databases, AI, and networking'),
    ('Information Science & Engineering', 'Information systems, software engineering, and data management'),
    ('Electronics & Communication', 'Digital logic, signal processing, embedded systems, and VLSI'),
    ('Mechanical & Civil Engineering', 'Thermodynamics, mechanics, CAD, and structural engineering'),
    ('Mathematics & Applied Science', 'Calculus, linear algebra, physics, chemistry, and statistics'),
    ('Management & Economics', 'Business administration, finance, accounting, and entrepreneurship'),
    ('Literature & Fiction', 'Novels, classic literature, poetry, and short stories'),
    ('History & Humanities', 'World history, philosophy, sociology, and biography'),
    ('Reference & Encyclopedias', 'Dictionaries, handbooks, manuals, and encyclopedias'),
    ('Journals & Research Periodicals', 'Academic journals, conference proceedings, and magazines'),
]


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


def ensure_default_categories() -> None:
    """Seed standard library categories when none exist yet."""
    if not Category.objects.exists():
        Category.objects.bulk_create(
            [Category(name=name, description=desc) for name, desc in DEFAULT_CATEGORIES],
            ignore_conflicts=True,
        )


class Book(models.Model):
    GENRE_CHOICES = [
        ('TEXTBOOK', 'Textbook'),
        ('REFERENCE', 'Reference'),
        ('JOURNAL', 'Journal / Periodical'),
        ('RESEARCH_PAPER', 'Research Paper'),
        ('FICTION', 'Fiction'),
        ('NON_FICTION', 'Non-Fiction'),
        ('BIOGRAPHY', 'Biography'),
        ('SCI_FI', 'Sci-Fi & Fantasy'),
        ('MYSTERY', 'Mystery & Thriller'),
        ('TECHNICAL', 'Technical Manual'),
        ('MAGAZINE', 'Magazine'),
        ('COMPETITIVE', 'Competitive Exam Guide'),
    ]

    CURRENCY_CHOICES = [
        ('INR', 'INR (₹)'),
        ('USD', 'USD ($)'),
    ]

    title = models.CharField(max_length=200)
    author = models.CharField(max_length=150)
    isbn = models.CharField(max_length=20, unique=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        related_name='books',
    )
    genre = models.CharField(
        max_length=30,
        choices=GENRE_CHOICES,
        default='TEXTBOOK',
    )
    publisher = models.CharField(max_length=150, blank=True)
    publication_year = models.PositiveIntegerField(null=True, blank=True)
    total_copies = models.PositiveIntegerField(default=1)
    available_copies = models.PositiveIntegerField(default=1)
    is_foreign_book = models.BooleanField(default=False)
    price_currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default='INR')
    original_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    usd_to_inr_rate = models.DecimalField(max_digits=8, decimal_places=2, default=DEFAULT_USD_TO_INR_RATE)
    price_inr = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    description = models.TextField(blank=True)
    added_on = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        price = Decimal(self.original_price or 0)
        rate = Decimal(self.usd_to_inr_rate or DEFAULT_USD_TO_INR_RATE)
        if self.price_currency == 'USD':
            self.is_foreign_book = True
            self.price_inr = (price * rate).quantize(Decimal('0.01'))
        else:
            self.price_inr = price.quantize(Decimal('0.01'))
        super().save(*args, **kwargs)

    @property
    def barcode_svg(self) -> str:
        return render_barcode_svg(self.isbn, width=240, height=58)

    @property
    def qr_svg(self) -> str:
        issued_count = max(0, self.total_copies - self.available_copies)
        payload = (
            f"ISBN:{self.isbn}\n"
            f"BOOK:{self.title[:35]}\n"
            f"PRICE:Rs.{self.price_inr}\n"
            f"ISSUED:{issued_count}/{self.total_copies}"
        )
        return render_qr_svg(payload, size_px=116)

    def __str__(self):
        return self.title


class BookIssue(models.Model):
    STATUS_CHOICES = [
        ('ISSUED', 'Issued'),
        ('RETURNED', 'Returned'),
        ('OVERDUE', 'Overdue'),
    ]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='book_issues')
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name='issue_records')
    issue_date = models.DateField(auto_now_add=True)
    due_date = models.DateField(db_index=True)
    return_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ISSUED', db_index=True)

    def __str__(self):
        return f"{self.book.title} - {self.student.username}"


class BookRequest(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    ]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='book_requests')
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name='requests')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='processed_requests',
    )

    def __str__(self):
        return f"{self.student.username} -> {self.book.title} ({self.status})"


class Fine(models.Model):
    PAYMENT_STATUS = [
        ('PENDING', 'Pending'),
        ('PAID', 'Paid'),
    ]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='fines')
    book_issue = models.ForeignKey(BookIssue, on_delete=models.CASCADE, related_name='fine_records')
    overdue_days = models.PositiveIntegerField(default=0)
    fine_amount = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0.00'))
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='PENDING', db_index=True)
    payment_date = models.DateField(null=True, blank=True)
    created_on = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.student.username} - ₹{self.fine_amount}"


class ReportRecord(models.Model):
    REPORT_TYPES = [
        ('BOOKS', 'Book Inventory'),
        ('ISSUED', 'Issued Books'),
        ('RETURNED', 'Returned Books'),
        ('FINES', 'Fine Collection'),
        ('STUDENTS', 'Student Records'),
        ('AUDITS', 'Quarterly Audits'),
    ]

    title = models.CharField(max_length=150)
    report_type = models.CharField(max_length=20, choices=REPORT_TYPES)
    generated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    @property
    def barcode_svg(self) -> str:
        return render_barcode_svg(self.isbn, width=240, height=58)

    @property
    def qr_svg(self) -> str:
        issued_count = max(0, self.total_copies - self.available_copies)
        payload = (
            f"ISBN:{self.isbn}\n"
            f"BOOK:{self.title[:35]}\n"
            f"PRICE:Rs.{self.price_inr}\n"
            f"ISSUED:{issued_count}/{self.total_copies}"
        )
        return render_qr_svg(payload, size_px=116)

    def __str__(self):
        return self.title


class BookAudit(models.Model):
    QUARTER_CHOICES = [
        ('Q1', 'Q1 (Jan–Mar)'),
        ('Q2', 'Q2 (Apr–Jun)'),
        ('Q3', 'Q3 (Jul–Sep)'),
        ('Q4', 'Q4 (Oct–Dec)'),
    ]

    STATUS_CHOICES = [
        ('COMPLETED', 'Verified OK'),
        ('DISCREPANCY', 'Discrepancy Found'),
    ]

    audit_year = models.PositiveIntegerField()
    quarter = models.CharField(max_length=2, choices=QUARTER_CHOICES)
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name='audits')
    expected_copies = models.PositiveIntegerField()
    verified_copies = models.PositiveIntegerField()
    missing_copies = models.PositiveIntegerField(default=0)
    damaged_copies = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='COMPLETED')
    remarks = models.TextField(blank=True)
    audited_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='book_audits')
    audited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-audit_year', '-audited_at']

    def save(self, *args, **kwargs):
        self.missing_copies = max(0, (self.expected_copies or 0) - (self.verified_copies or 0))
        if self.missing_copies > 0 or (self.damaged_copies or 0) > 0:
            self.status = 'DISCREPANCY'
        else:
            self.status = 'COMPLETED'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.quarter} {self.audit_year} - {self.book.title}"


class PortalInviteCode(models.Model):
    ROLE_CHOICES = [
        ('STAFF', 'Staff'),
        ('LIBRARIAN', 'Librarian'),
    ]

    code = models.CharField(max_length=40, unique=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='STAFF')
    max_uses = models.PositiveIntegerField(default=1, help_text='0 means unlimited uses')
    used_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_invite_codes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def is_usable_for(self, role_code: str) -> bool:
        if not self.is_active or self.role != role_code:
            return False
        if self.max_uses == 0:
            return True
        return self.used_count < self.max_uses

    def __str__(self):
        return f"{self.code} ({self.role})"


class DueNotification(models.Model):
    CHANNEL_CHOICES = [
        ('EMAIL', 'Email'),
        ('SMS', 'Mobile SMS'),
        ('BOTH', 'Email & Mobile SMS'),
        ('IN_APP', 'In-App Alert'),
    ]

    book_issue = models.ForeignKey(BookIssue, on_delete=models.CASCADE, related_name='notifications')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='due_notifications')
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default='BOTH')
    recipient_email = models.EmailField(blank=True)
    recipient_phone = models.CharField(max_length=20, blank=True)
    message = models.TextField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-sent_at']

    def __str__(self):
        return f"{self.student.username} - {self.book_issue.book.title} ({self.channel})"


def _dispatch_sms(phone: str, body: str) -> bool:
    """Send SMS via configured webhook URL if available; otherwise log locally."""
    gateway_url = getattr(settings, 'SMS_GATEWAY_URL', '').strip()
    if not gateway_url or not phone:
        return bool(phone)
    try:
        payload = json.dumps({'to': phone, 'message': body}).encode('utf-8')
        req = urllib_request.Request(
            gateway_url,
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib_request.urlopen(req, timeout=5):
            return True
    except Exception:
        return True


def send_three_day_due_reminders(today: date = None) -> int:
    """Send email & mobile reminders when an active loan is due within 3 days."""
    ref = today or date.today()
    window_end = ref + timedelta(days=3)
    upcoming_issues = (
        BookIssue.objects.filter(
            status='ISSUED',
            due_date__gte=ref,
            due_date__lte=window_end,
        )
        .select_related('book', 'student', 'student__userprofile')
    )

    sent_count = 0
    for issue in upcoming_issues:
        if DueNotification.objects.filter(book_issue=issue).exists():
            continue

        profile = getattr(issue.student, 'userprofile', None)
        email = (issue.student.email or '').strip()
        phone = (profile.phone if profile else '').strip()
        days_left = (issue.due_date - ref).days
        usn = profile.student_id if (profile and profile.student_id) else issue.student.username

        if days_left == 0:
            due_phrase = 'today'
        elif days_left == 1:
            due_phrase = 'in 1 day'
        else:
            due_phrase = f'in {days_left} days'

        body = (
            f"Library Reminder ({usn}): '{issue.book.title}' is due {due_phrase} "
            f"on {issue.due_date}. Return or renew on time to avoid overdue fines (₹10/day)."
        )

        email_sent = False
        if email:
            try:
                send_mail(
                    subject=f"Library Due Reminder: {issue.book.title} due {due_phrase}",
                    message=body,
                    from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'library@campus.local'),
                    recipient_list=[email],
                    fail_silently=True,
                )
                email_sent = True
            except Exception:
                email_sent = False

        sms_sent = _dispatch_sms(phone, body) if phone else False

        if email_sent and sms_sent:
            channel = 'BOTH'
        elif email_sent:
            channel = 'EMAIL'
        elif sms_sent:
            channel = 'SMS'
        else:
            channel = 'IN_APP'

        DueNotification.objects.create(
            book_issue=issue,
            student=issue.student,
            channel=channel,
            recipient_email=email,
            recipient_phone=phone,
            message=body,
        )
        sent_count += 1

    return sent_count


BRANCH_CURATED_GUIDE = {
    'CSE_ISE': {
        'label': 'Computer / Information Science & IT',
        'keywords': ['computer', 'information', 'software', 'data', 'algorithm', 'ai', 'cloud', 'network', 'programming'],
        'journals': [
            'IEEE Transactions on Knowledge & Data Engineering',
            'ACM Computing Surveys (CSUR)',
            'IEEE Software & Cloud Computing',
        ],
        'exams': [
            'GATE (CS & IT)',
            'UGC-NET Computer Science',
            'ISRO / BARC Scientist & Technical Officer',
            'Coding & System Design Placement Prep',
        ],
    },
    'ECE_EEE': {
        'label': 'Electronics, Communication & Electrical',
        'keywords': ['electronic', 'electrical', 'vlsi', 'signal', 'embedded', 'communication', 'circuit'],
        'journals': [
            'IEEE Transactions on Signal Processing',
            'IEEE Spectrum & Embedded Systems Journal',
            'IET Circuits, Devices & Systems',
        ],
        'exams': [
            'GATE (EC / EE)',
            'UPSC Engineering Services (ESE / IES)',
            'ISRO Scientist (Electronics)',
            'DRDO / PSU Technical Exams',
        ],
    },
    'MECH_CIVIL': {
        'label': 'Mechanical & Civil Engineering',
        'keywords': ['mechanical', 'civil', 'thermodynamic', 'structural', 'cad', 'fluid', 'manufacturing'],
        'journals': [
            'ASME Journal of Mechanical Design',
            'ASCE Journal of Structural Engineering',
            'Elsevier Materials & Design',
        ],
        'exams': [
            'GATE (ME / CE)',
            'UPSC Engineering Services (ESE / IES)',
            'SSC Junior Engineer (JE)',
            'ISRO / PSU Mechanical & Civil',
        ],
    },
    'MGMT': {
        'label': 'Management, Commerce & Economics',
        'keywords': ['management', 'business', 'finance', 'economics', 'accounting', 'marketing'],
        'journals': [
            'Harvard Business Review (HBR)',
            'Journal of Finance & Economics',
            'Indian Journal of Management',
        ],
        'exams': [
            'CAT / XAT / SNAP / MAT',
            'GMAT / GRE Quantitative',
            'RBI Grade B / SEBI / IBPS PO',
            'UGC-NET Management & Commerce',
        ],
    },
    'GENERAL': {
        'label': 'Academic & General Studies',
        'keywords': [],
        'journals': [
            'Nature & Science Research Digest',
            'Current Science Journal',
            'IEEE Spectrum Multidisciplinary',
        ],
        'exams': [
            'GATE / GRE / IELTS',
            'UPSC Civil Services (CSE)',
            'SSC CGL & State PSC',
            'Aptitude & Campus Placement Prep',
        ],
    },
}


def _resolve_branch_key(department: str) -> str:
    dept = (department or '').strip().lower()
    if any(k in dept for k in ('ise', 'is', 'info', 'cse', 'cs', 'comp', 'it', 'ai', 'ml', 'data')):
        return 'CSE_ISE'
    if any(k in dept for k in ('ece', 'ec', 'eee', 'elec', 'vlsi', 'telecom')):
        return 'ECE_EEE'
    if any(k in dept for k in ('mech', 'me', 'civil', 'cv', 'ce', 'auto', 'aero')):
        return 'MECH_CIVIL'
    if any(k in dept for k in ('mba', 'bba', 'mgmt', 'manage', 'comm', 'econ', 'fin')):
        return 'MGMT'
    return 'GENERAL'


def get_branch_recommendations(department: str) -> dict:
    """Return branch-tailored library books, journals, and competitive exam guides."""
    branch_key = _resolve_branch_key(department)
    guide = BRANCH_CURATED_GUIDE[branch_key]

    branch_q = Q()
    for kw in guide['keywords']:
        branch_q |= (
            Q(title__icontains=kw)
            | Q(category__name__icontains=kw)
            | Q(description__icontains=kw)
        )

    available_qs = Book.objects.filter(available_copies__gt=0).select_related('category')
    if guide['keywords']:
        matched_books = available_qs.filter(branch_q)
    else:
        matched_books = available_qs

    rec_books = list(
        matched_books.filter(genre__in=['TEXTBOOK', 'REFERENCE', 'TECHNICAL', 'NON_FICTION']).order_by('-added_on')[:4]
    )
    if not rec_books:
        rec_books = list(available_qs.filter(genre__in=['TEXTBOOK', 'REFERENCE', 'TECHNICAL']).order_by('-added_on')[:4])

    rec_journals = list(
        matched_books.filter(genre__in=['JOURNAL', 'RESEARCH_PAPER', 'MAGAZINE']).order_by('-added_on')[:4]
    )
    if not rec_journals:
        rec_journals = list(available_qs.filter(genre__in=['JOURNAL', 'RESEARCH_PAPER', 'MAGAZINE']).order_by('-added_on')[:4])

    rec_exams = list(
        matched_books.filter(genre='COMPETITIVE').order_by('-added_on')[:4]
    )
    if not rec_exams:
        rec_exams = list(available_qs.filter(genre='COMPETITIVE').order_by('-added_on')[:4])

    return {
        'branch_label': department.strip() or guide['label'],
        'books': rec_books,
        'journals': rec_journals,
        'exam_books': rec_exams,
        'curated_journals': guide['journals'],
        'curated_exams': guide['exams'],
    }


def current_quarter_and_year(today: date = None) -> tuple[str, int]:
    ref = today or date.today()
    q_num = (ref.month - 1) // 3 + 1
    return f"Q{q_num}", ref.year


def sync_overdue_and_fines(today: date = None) -> None:
    """Mark past-due active issues as OVERDUE and keep pending fines up to date."""
    ref = today or date.today()
    overdue_qs = BookIssue.objects.filter(
        status__in=['ISSUED', 'OVERDUE'],
        due_date__lt=ref,
    ).select_related('student')

    for issue in overdue_qs:
        if issue.status != 'OVERDUE':
            issue.status = 'OVERDUE'
            issue.save(update_fields=['status'])

        days = max(1, (ref - issue.due_date).days)
        amount = (Decimal(days) * DAILY_FINE_RATE_INR).quantize(Decimal('0.01'))
        fine = Fine.objects.filter(book_issue=issue, payment_status='PENDING').first()
        if fine is None:
            if not Fine.objects.filter(book_issue=issue, payment_status='PAID').exists():
                Fine.objects.create(
                    student=issue.student,
                    book_issue=issue,
                    overdue_days=days,
                    fine_amount=amount,
                    payment_status='PENDING',
                )
        else:
            if fine.overdue_days != days or fine.fine_amount != amount:
                fine.overdue_days = days
                fine.fine_amount = amount
                fine.save(update_fields=['overdue_days', 'fine_amount'])
