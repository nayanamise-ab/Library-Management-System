
from django.db import models
from django.contrib.auth.models import User


class ReportRecord(models.Model):

    REPORT_TYPES = [
        ('BOOKS', 'Book Inventory'),
        ('ISSUED', 'Issued Books'),
        ('RETURNED', 'Returned Books'),
        ('FINES', 'Fine Collection'),
        ('STUDENTS', 'Student Records'),
    ]

    title = models.CharField(max_length=150)

    report_type = models.CharField(
        max_length=20,
        choices=REPORT_TYPES
    )

    generated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    description = models.TextField(blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title
