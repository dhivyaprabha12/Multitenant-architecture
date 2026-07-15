from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Tenant, Hospital, CustomUser, Patient, Doctor, Consultation, Prescription, MedicalReport, ChatHistory, AuditLog

class CustomUserAdmin(UserAdmin):
    model = CustomUser
    list_display = ['username', 'email', 'tenant', 'role', 'is_staff']
    fieldsets = UserAdmin.fieldsets + (
        ('Tenant & Role Settings', {'fields': ('tenant', 'role')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Tenant & Role Settings', {'fields': ('tenant', 'role')}),
    )

@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ['name', 'subdomain', 'is_active', 'created_at']
    search_fields = ['name', 'subdomain']

@admin.register(Hospital)
class HospitalAdmin(admin.ModelAdmin):
    list_display = ['name', 'contact_email', 'phone_number', 'tenant']
    search_fields = ['name', 'contact_email']

@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ['name', 'patient_id', 'age', 'gender', 'phone_number', 'tenant']
    search_fields = ['name', 'patient_id', 'phone_number']

@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ['name', 'specialty', 'phone_number', 'email', 'tenant']
    search_fields = ['name', 'specialty']

@admin.register(Consultation)
class ConsultationAdmin(admin.ModelAdmin):
    list_display = ['patient', 'doctor', 'visit_date', 'diagnosis', 'tenant']
    list_filter = ['visit_date']
    search_fields = ['patient__name', 'doctor__name', 'diagnosis']

@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ['medicine_name', 'patient', 'doctor', 'dosage', 'frequency', 'tenant']
    search_fields = ['medicine_name', 'patient__name', 'doctor__name']

@admin.register(MedicalReport)
class MedicalReportAdmin(admin.ModelAdmin):
    list_display = ['patient', 'report_type', 'description', 'uploaded_at', 'tenant']
    search_fields = ['patient__name', 'description']

@admin.register(ChatHistory)
class ChatHistoryAdmin(admin.ModelAdmin):
    list_display = ['doctor', 'created_at', 'tenant']
    list_filter = ['created_at']

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['user', 'action', 'timestamp', 'tenant']
    list_filter = ['timestamp']
    search_fields = ['user__username', 'action', 'details']

admin.site.register(CustomUser, CustomUserAdmin)
