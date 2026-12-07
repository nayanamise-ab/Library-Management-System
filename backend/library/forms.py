import re
from django import forms
from django.contrib.auth.models import User

from .models import Book, Category, UserProfile


class RoleLoginForm(forms.Form):
    """Login form shared across Librarian, Staff, and Student portals."""

    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'placeholder': 'Enter your username',
            'autocomplete': 'username',
        }),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password',
        }),
    )

    def __init__(self, *args, portal_key: str = None, **kwargs):
        super().__init__(*args, **kwargs)
        if portal_key == 'student':
            self.fields['username'].widget.attrs['placeholder'] = 'Enter your USN (e.g. 1KT24IS042)'


class RoleRegisterForm(forms.Form):
    """Registration form that provisions a User and role-specific UserProfile."""

    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'placeholder': 'First name'}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Last name'}),
    )
    username = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Choose a username'}),
    )
    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={'placeholder': 'Email address (optional)'}),
    )
    phone = forms.CharField(
        max_length=15,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Phone number (optional)'}),
    )
    identifier = forms.CharField(
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'ID number (e.g. STF-201)'}),
    )
    department = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Department (optional)'}),
    )
    password = forms.CharField(
        min_length=6,
        widget=forms.PasswordInput(attrs={'placeholder': 'Create a password (min 6 chars)'}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'placeholder': 'Confirm password'}),
    )

    def __init__(self, *args, role_code: str = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.role_code = role_code
        if role_code == 'STUDENT':
            self.fields['identifier'].required = True
            self.fields['identifier'].widget.attrs['placeholder'] = 'Enter USN (e.g. 1KT24IS042)'
            self.fields['username'].required = False
        else:
            self.fields['username'].required = True

    def clean_identifier(self):
        identifier = self.cleaned_data.get('identifier', '').strip().upper()
        if self.role_code == 'STUDENT':
            if not re.fullmatch(r'[A-Z0-9-]{5,30}', identifier):
                raise forms.ValidationError('Enter a valid USN (e.g. 1KT24IS042).')
            if UserProfile.objects.filter(student_id__iexact=identifier).exists():
                raise forms.ValidationError('A student with this USN is already registered.')
        return identifier

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if username and User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already taken.')
        return username

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')
        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', 'Passwords do not match.')

        if self.role_code == 'STUDENT':
            usn = cleaned_data.get('identifier')
            username = cleaned_data.get('username')
            if usn and not username:
                if User.objects.filter(username__iexact=usn).exists():
                    self.add_error('identifier', 'A student with this USN is already registered.')
                cleaned_data['username'] = usn
        return cleaned_data

    def save(self, role_code: str) -> User:
        identifier = self.cleaned_data.get('identifier', '').strip().upper()
        username = self.cleaned_data.get('username') or identifier
        user = User.objects.create_user(
            username=username,
            email=self.cleaned_data.get('email', ''),
            password=self.cleaned_data['password'],
            first_name=self.cleaned_data['first_name'],
            last_name=self.cleaned_data.get('last_name', ''),
        )
        UserProfile.objects.create(
            user=user,
            role=role_code,
            phone=self.cleaned_data.get('phone', '').strip(),
            department=self.cleaned_data.get('department', '').strip(),
            student_id=identifier if role_code == 'STUDENT' else '',
            staff_id=identifier if role_code in {'STAFF', 'LIBRARIAN'} else '',
        )
        return user


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'New category name (e.g. Data Science)'}),
            'description': forms.TextInput(attrs={'placeholder': 'Short description (optional)'}),
        }


class BookForm(forms.ModelForm):
    class Meta:
        model = Book
        fields = [
            'title',
            'author',
            'isbn',
            'category',
            'genre',
            'publisher',
            'publication_year',
            'total_copies',
            'available_copies',
            'description',
        ]
        labels = {
            'genre': 'Genre / Journal Type',
        }
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Enter book title'}),
            'author': forms.TextInput(attrs={'placeholder': 'Enter author name'}),
            'isbn': forms.TextInput(attrs={'placeholder': 'Enter ISBN number'}),
            'publisher': forms.TextInput(attrs={'placeholder': 'Enter publisher (optional)'}),
            'publication_year': forms.NumberInput(attrs={'placeholder': 'e.g. 2024'}),
            'description': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Enter book description'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.order_by('name')
        self.fields['category'].empty_label = 'Select book category'

    def clean(self):
        cleaned_data = super().clean()
        total = cleaned_data.get('total_copies')
        available = cleaned_data.get('available_copies')
        if total is not None and available is not None and available > total:
            self.add_error('available_copies', 'Available copies cannot exceed total copies.')
        return cleaned_data

