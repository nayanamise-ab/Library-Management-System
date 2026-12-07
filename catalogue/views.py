
from django.shortcuts import render, redirect
from django.contrib import messages

from .models import Book
from .forms import BookForm


def book_list(request):

    if request.method == 'POST':
        form = BookForm(request.POST)

        if form.is_valid():
            form.save()
            messages.success(request, 'Book added successfully!')
            return redirect('book_list')

    else:
        form = BookForm()

    books = Book.objects.all().order_by('-id')

    context = {
        'form': form,
        'books': books,
    }

    return render(request, 'books.html', context)
