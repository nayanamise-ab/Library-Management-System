from django.urls import path
from . import views

urlpatterns = [
    path('', views.portal_select, name='portal_select'),
    path('login/<str:portal_key>/', views.role_login, name='role_login'),
    path('register/<str:portal_key>/', views.role_register, name='role_register'),
    path('logout/', views.role_logout, name='role_logout'),
    path('dashboard/librarian/', views.librarian_dashboard, name='librarian_dashboard'),
    path('dashboard/staff/', views.staff_dashboard, name='staff_dashboard'),
    path('dashboard/student/', views.student_dashboard, name='student_dashboard'),
    path('books/', views.book_list, name='book_list'),
]

