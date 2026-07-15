from django.urls import path
from . import views
from . import views_ai

urlpatterns = [
    # Auth
    path('', views.login_view, name='login'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    
    # Dashboards
    path('dashboard/', views.dashboard_view, name='dashboard'),
    path('superadmin/', views.superadmin_dashboard, name='superadmin_dashboard'),
    path('superadmin/toggle-tenant/<uuid:tenant_id>/', views.toggle_tenant_status, name='toggle_tenant_status'),
    path('superadmin/check-availability/', views.check_field_availability, name='check_field_availability'),
    path('hospitaladmin/', views.hospitaladmin_dashboard, name='hospitaladmin_dashboard'),
    
    # Receptionist Workflow
    path('receptionist/', views.receptionist_dashboard, name='receptionist_dashboard'),
    path('receptionist/patient/<int:patient_id>/edit/', views.receptionist_edit_patient, name='receptionist_edit_patient'),
    path('receptionist/patient/<int:patient_id>/assign-doctor/', views.receptionist_assign_doctor, name='receptionist_assign_doctor'),
    
    # Doctor Workflow
    path('doctor/', views.doctor_dashboard, name='doctor_dashboard'),
    path('doctor/patient/<int:patient_pk>/', views.patient_timeline, name='patient_timeline'),
    path('doctor/patient/<int:patient_pk>/consult/', views.add_consultation, name='add_consultation'),
    path('doctor/consultation/<uuid:consultation_id>/complete/', views.complete_consultation, name='complete_consultation'),
    path('doctor/patient/<int:patient_pk>/upload-report/', views.upload_report, name='upload_report'),
    
    # AI Doctor Assistant
    path('doctor/ai-assistant/', views_ai.ai_assistant_view, name='ai_assistant'),
    path('doctor/ai-assistant/chat/', views_ai.ai_chat_endpoint, name='ai_chat_endpoint'),
    path('doctor/ai-assistant/clear-chat/', views_ai.clear_chat_history, name='clear_chat_history'),
]
