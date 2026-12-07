
from django.db import models
from django.contrib.auth.models import User
from circulation.models import BookIssue


class Fine(models.Model):

    PAYMENT_STATUS = [
        ('PENDING', 'Pending'),
        ('PAID', 'Paid'),
    ]

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='fines'
    )

    book_issue = models.ForeignKey(
        BookIssue,
        on_delete=models.CASCADE,
        related_name='fine_records'
    )

    overdue_days = models.PositiveIntegerField(default=0)
    fine_amount = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=0.00
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS,
        default='PENDING'
    )

    payment_date = models.DateField(null=True, blank=True)
    created_on = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.student.username} - ₹{self.fine_amount}"
