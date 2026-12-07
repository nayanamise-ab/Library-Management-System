
from django.db import models
from django.contrib.auth.models import User
from catalogue.models import Book


class BookIssue(models.Model):

    STATUS_CHOICES = [
        ('ISSUED', 'Issued'),
        ('RETURNED', 'Returned'),
        ('OVERDUE', 'Overdue'),
    ]

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='book_issues'
    )

    book = models.ForeignKey(
        Book,
        on_delete=models.CASCADE,
        related_name='issue_records'
    )

    issue_date = models.DateField(auto_now_add=True)
    due_date = models.DateField()
    return_date = models.DateField(null=True, blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='ISSUED'
    )

    def __str__(self):
        return f"{self.book.title} - {self.student.username}"
