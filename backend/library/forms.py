from datetime import date, timedelta
import re
import secrets

from django import forms
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import F

from .models import (
    Book,
    BookAudit,
    Category,
    DEFAULT_USD_TO_INR_RATE,
    PortalInviteCode,
    UserProfile,
    current_quarter_and_year,
)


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
    invite_code = forms.CharField(
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Portal invite code'}),
    )
    password = forms.CharField(
        min_length=8,
        widget=forms.PasswordInput(attrs={'placeholder': 'Create a strong password (min 8 chars)'}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'placeholder': 'Confirm password'}),
    )

    def __init__(self, *args, role_code: str = None, require_invite: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.role_code = role_code
        self.matched_invite = None
        self.require_invite = require_invite and role_code in {'LIBRARIAN', 'STAFF'}
        if role_code == 'STUDENT':
            self.fields['identifier'].required = True
            self.fields['identifier'].widget.attrs['placeholder'] = 'Enter USN (e.g. 1KT24IS042)'
            self.fields['username'].required = False
        else:
            self.fields['username'].required = True
            if self.require_invite:
                self.fields['invite_code'].required = True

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

    def clean_invite_code(self):
        code = self.cleaned_data.get('invite_code', '').strip()
        if not self.require_invite:
            return code

        db_invite = PortalInviteCode.objects.filter(
            code__iexact=code,
            role=self.role_code,
        ).first()
        if db_invite is not None:
            if not db_invite.is_usable_for(self.role_code):
                raise forms.ValidationError('This invite code has been revoked or reached its usage limit.')
            self.matched_invite = db_invite
            return db_invite.code

        expected = (
            settings.LIBRARIAN_INVITE_CODE
            if self.role_code == 'LIBRARIAN'
            else settings.STAFF_INVITE_CODE
        )
        if not expected or code != expected:
            raise forms.ValidationError('Invalid or expired portal invite code.')
        return code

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

        if password:
            temp_user = User(
                username=cleaned_data.get('username') or '',
                first_name=cleaned_data.get('first_name') or '',
                last_name=cleaned_data.get('last_name') or '',
                email=cleaned_data.get('email') or '',
            )
            try:
                validate_password(password, user=temp_user)
            except DjangoValidationError as exc:
                for msg in exc.messages:
                    self.add_error('password', msg)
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
        if self.matched_invite is not None:
            PortalInviteCode.objects.filter(pk=self.matched_invite.pk).update(
                used_count=F('used_count') + 1
            )
            self.matched_invite.refresh_from_db()
            if self.matched_invite.max_uses > 0 and self.matched_invite.used_count >= self.matched_invite.max_uses:
                self.matched_invite.is_active = False
                self.matched_invite.save(update_fields=['is_active'])
        return user


class PortalInviteCodeForm(forms.ModelForm):
    """Form for Librarians to create custom or auto-generated invite codes."""

    code = forms.CharField(
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Leave blank to auto-generate (e.g. STF-8K2M9A)'}),
        label='Invite Code (optional)',
    )

    class Meta:
        model = PortalInviteCode
        fields = ['role', 'code', 'max_uses']
        labels = {
            'role': 'Target Portal Role',
            'max_uses': 'Max Uses (0 = unlimited)',
        }
        widgets = {
            'max_uses': forms.NumberInput(attrs={'min': '0'}),
        }

    def clean_code(self):
        raw = self.cleaned_data.get('code', '').strip().upper()
        if raw:
            if not re.fullmatch(r'[A-Z0-9-]{4,40}', raw):
                raise forms.ValidationError('Use 4–40 letters, numbers, or hyphens.')
            if PortalInviteCode.objects.filter(code__iexact=raw).exists():
                raise forms.ValidationError('This invite code already exists.')
        return raw

    def save(self, commit=True):
        instance = super().save(commit=False)
        if not instance.code:
            prefix = 'LIB' if instance.role == 'LIBRARIAN' else 'STF'
            alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
            while True:
                candidate = f"{prefix}-{''.join(secrets.choice(alphabet) for _ in range(6))}"
                if not PortalInviteCode.objects.filter(code__iexact=candidate).exists():
                    instance.code = candidate
                    break
        if commit:
            instance.save()
        return instance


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
            'is_foreign_book',
            'price_currency',
            'original_price',
            'usd_to_inr_rate',
            'description',
        ]
        labels = {
            'genre': 'Genre / Journal Type',
            'is_foreign_book': 'Foreign Book',
            'price_currency': 'Price Currency',
            'original_price': 'Book Price',
            'usd_to_inr_rate': 'USD → INR Rate (₹)',
        }
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Enter book title'}),
            'author': forms.TextInput(attrs={'placeholder': 'Enter author name'}),
            'isbn': forms.TextInput(attrs={'placeholder': 'Enter ISBN number'}),
            'publisher': forms.TextInput(attrs={'placeholder': 'Enter publisher (optional)'}),
            'publication_year': forms.NumberInput(attrs={'placeholder': 'e.g. 2024'}),
            'original_price': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
            'usd_to_inr_rate': forms.NumberInput(attrs={'step': '0.01', 'min': '1'}),
            'description': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Enter book description'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.order_by('name')
        self.fields['category'].empty_label = 'Select book category'
        if not self.initial.get('usd_to_inr_rate'):
            self.initial['usd_to_inr_rate'] = DEFAULT_USD_TO_INR_RATE

    def clean(self):
        cleaned_data = super().clean()
        total = cleaned_data.get('total_copies')
        available = cleaned_data.get('available_copies')
        if total is not None and available is not None and available > total:
            self.add_error('available_copies', 'Available copies cannot exceed total copies.')
        if cleaned_data.get('price_currency') == 'USD':
            cleaned_data['is_foreign_book'] = True
        return cleaned_data


class BookIssueForm(forms.Form):
    """Issue a book to a student looked up by USN."""

    student_usn = forms.CharField(
        max_length=30,
        widget=forms.TextInput(attrs={'placeholder': 'Enter Student USN (e.g. 1KT24IS042)'}),
        label='Student USN',
    )
    book = forms.ModelChoiceField(
        queryset=Book.objects.none(),
        empty_label='Select available book',
    )
    due_date = forms.DateField(
        widget=forms.DateInput(attrs={'type': 'date'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['book'].queryset = Book.objects.filter(available_copies__gt=0).order_by('title')
        if not self.initial.get('due_date'):
            self.initial['due_date'] = date.today() + timedelta(days=14)

    def clean_student_usn(self):
        usn = self.cleaned_data['student_usn'].strip().upper()
        profile = (
            UserProfile.objects.select_related('user')
            .filter(role='STUDENT', student_id__iexact=usn)
            .first()
        )
        if profile is None:
            raise forms.ValidationError(f'No registered student found with USN "{usn}".')
        self.student_user = profile.user
        return usn

    def clean_due_date(self):
        due = self.cleaned_data['due_date']
        if due < date.today():
            raise forms.ValidationError('Due date cannot be in the past.')
        return due


class BookAuditForm(forms.ModelForm):
    """Quarterly physical inventory audit entry for Librarians."""

    class Meta:
        model = BookAudit
        fields = [
            'audit_year',
            'quarter',
            'book',
            'expected_copies',
            'verified_copies',
            'damaged_copies',
            'remarks',
        ]
        widgets = {
            'audit_year': forms.NumberInput(attrs={'min': '2020', 'max': '2100'}),
            'verified_copies': forms.NumberInput(attrs={'min': '0'}),
            'damaged_copies': forms.NumberInput(attrs={'min': '0'}),
            'remarks': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Audit notes or shelf location check'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        quarter, year = current_quarter_and_year()
        self.fields['book'].queryset = Book.objects.order_by('title')
        self.fields['book'].empty_label = 'Select book to audit'
        self.initial.setdefault('quarter', quarter)
        self.initial.setdefault('audit_year', year)
