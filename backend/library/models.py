from django.contrib.auth.models import User
from django.db import models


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
    student_id = models.CharField(max_length=30, blank=True)
    staff_id = models.CharField(max_length=30, blank=True)
    department = models.CharField(max_length=100, blank=True)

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
    description = models.TextField(blank=True)
    added_on = models.DateTimeField(auto_now_add=True)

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
    due_date = models.DateField()
    return_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ISSUED')

    def __str__(self):
        return f"{self.book.title} - {self.student.username}"


class Fine(models.Model):
    PAYMENT_STATUS = [
        ('PENDING', 'Pending'),
        ('PAID', 'Paid'),
    ]

    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='fines')
    book_issue = models.ForeignKey(BookIssue, on_delete=models.CASCADE, related_name='fine_records')
    overdue_days = models.PositiveIntegerField(default=0)
    fine_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0.00)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='PENDING')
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
    ]

    title = models.CharField(max_length=150)
    report_type = models.CharField(max_length=20, choices=REPORT_TYPES)
    generated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title

