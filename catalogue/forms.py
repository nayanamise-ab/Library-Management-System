
from django import forms
from .models import Book


class BookForm(forms.ModelForm):

    class Meta:
        model = Book
        fields = [
            'title',
            'author',
            'isbn',
            'category',
            'publisher',
            'publication_year',
            'total_copies',
            'available_copies',
            'description',
        ]

        widgets = {
            'title': forms.TextInput(attrs={
                'placeholder': 'Enter book title'
            }),
            'author': forms.TextInput(attrs={
                'placeholder': 'Enter author name'
            }),
            'isbn': forms.TextInput(attrs={
                'placeholder': 'Enter ISBN number'
            }),
            'description': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Enter book description'
            }),
        }
