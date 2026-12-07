
from django.contrib import admin
from django.urls import path
from django.shortcuts import render

from catalogue.models import Book
from accounts.models import UserProfile
from circulation.models import BookIssue
from finance.models import Fine


def home(request):
    total_books = Book.objects.count()

    total_students = UserProfile.objects.filter(
        role='STUDENT'
    ).count()

    issued_books = BookIssue.objects.filter(
        status='ISSUED'
    ).count()

    pending_fines = Fine.objects.filter(
        payment_status='PENDING'
    ).count()

    total_fine_amount = sum(
        fine.fine_amount
        for fine in Fine.objects.filter(payment_status='PENDING')
    )

    context = {
        'total_books': total_books,
        'total_students': total_students,
        'issued_books': issued_books,
        'pending_fines': pending_fines,
        'total_fine_amount': total_fine_amount,
    }

    return render(request, 'dashboard.html', context)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('', home, name='home'),
]
