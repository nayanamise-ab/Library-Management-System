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
    path('books/<int:book_id>/edit/', views.book_edit, name='book_edit'),
    path('books/<int:book_id>/delete/', views.book_delete, name='book_delete'),

    path('circulation/', views.circulation_desk, name='circulation_desk'),
    path('scan/', views.scan_lookup, name='scan_lookup'),
    path('circulation/reminders/', views.trigger_due_reminders, name='trigger_due_reminders'),
    path('circulation/return/<int:issue_id>/', views.return_book, name='return_book'),
    path('circulation/request/<int:request_id>/<str:decision>/', views.process_book_request, name='process_book_request'),
    path('fines/pay/<int:fine_id>/', views.pay_fine, name='pay_fine'),

    path('student/request/<int:book_id>/', views.student_request_book, name='student_request_book'),
    path('student/renew/<int:issue_id>/', views.student_renew_book, name='student_renew_book'),
    path('student/profile/', views.student_update_contact, name='student_update_contact'),

    path('audits/', views.book_audits, name='book_audits'),
    path('reports/', views.reports_center, name='reports_center'),
    path('reports/export/<str:report_type>/', views.export_report_csv, name='export_report_csv'),
    path('members/', views.member_directory, name='member_directory'),
    path('invites/<int:invite_id>/toggle/', views.toggle_invite_code, name='toggle_invite_code'),
    path('invites/<int:invite_id>/delete/', views.delete_invite_code, name='delete_invite_code'),
]
