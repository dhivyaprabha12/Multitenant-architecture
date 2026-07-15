import uuid
from django.db import models
from django.contrib.auth.models import AbstractUser, UserManager

# Custom user manager to automatically assign SUPER_ADMIN role to superusers
class CustomUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault('role', 'SUPER_ADMIN')
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)

        if extra_fields.get('role') != 'SUPER_ADMIN':
            raise ValueError('Superuser must have role="SUPER_ADMIN".')

        return super().create_superuser(username, email, password, **extra_fields)

# Tenant Manager to automatically isolate queries by tenant
class TenantManager(models.Manager):
    def get_queryset(self):
        from .middleware import get_current_tenant_id
        tenant_id = get_current_tenant_id()
        queryset = super().get_queryset()
        if tenant_id:
            return queryset.filter(tenant_id=tenant_id)
        return queryset

# Tenant base model
class TenantModel(models.Model):
    tenant = models.ForeignKey('Tenant', on_delete=models.CASCADE)

    objects = TenantManager()
    unfiltered = models.Manager()

    class Meta:
        abstract = True

class Tenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    subdomain = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.name)

class Hospital(models.Model):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name='hospital')
    name = models.CharField(max_length=255)
    address = models.TextField()
    phone_number = models.CharField(max_length=20)
    contact_email = models.EmailField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return str(self.name)

class CustomUser(AbstractUser):
    ROLE_CHOICES = [
        ('SUPER_ADMIN', 'Super Admin'),
        ('HOSPITAL_ADMIN', 'Hospital Admin'),
        ('RECEPTIONIST', 'Receptionist'),
        ('DOCTOR', 'Doctor'),
    ]
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, null=True, blank=True, related_name='users')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='DOCTOR')

    objects = CustomUserManager()

    def __str__(self):
        return f"{self.username} ({self.role})"

class Patient(TenantModel):
    GENDER_CHOICES = [
        ('Male', 'Male'),
        ('Female', 'Female'),
        ('Other', 'Other'),
    ]
    patient_id = models.CharField(max_length=50, unique=True)  # System/Manual unique ID
    name = models.CharField(max_length=255)
    age = models.IntegerField()
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES)
    phone_number = models.CharField(max_length=20)
    address = models.TextField()
    blood_group = models.CharField(max_length=10)
    emergency_contact = models.CharField(max_length=100)
    registration_date = models.DateField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.patient_id})"

class Doctor(TenantModel):
    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, related_name='doctor_profile')
    name = models.CharField(max_length=255)
    specialty = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=20)
    email = models.EmailField()

    def __str__(self):
        return f"Dr. {self.name} ({self.specialty})"

class Consultation(TenantModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='consultations')
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='consultations')
    visit_date = models.DateField(auto_now_add=True)
    symptoms = models.TextField()
    diagnosis = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    follow_up_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"Consultation for {self.patient.name} on {self.visit_date}"

class Prescription(TenantModel):
    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE, related_name='prescriptions')
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='prescriptions')
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='prescriptions')
    medicine_name = models.CharField(max_length=255)
    dosage = models.CharField(max_length=100)      # e.g., "500 mg"
    frequency = models.CharField(max_length=100)   # e.g., "Once Daily", "1-0-1"
    duration = models.CharField(max_length=100)    # e.g., "5 days"

    def __str__(self):
        return f"{self.medicine_name} for {self.patient.name}"

class MedicalReport(TenantModel):
    REPORT_TYPES = [
        ('Blood Test', 'Blood Test Reports'),
        ('Scan', 'Scan Reports'),
        ('X-Ray', 'X-Ray Reports'),
        ('PDF', 'PDF Reports'),
        ('Other', 'Other Reports'),
    ]
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='reports')
    report_type = models.CharField(max_length=50, choices=REPORT_TYPES)
    file = models.FileField(upload_to='reports/')
    description = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.report_type} - {self.patient.name}"

class ChatHistory(TenantModel):
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name='chat_histories')
    query = models.TextField()
    response = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Chat by Dr. {self.doctor.name} on {self.created_at}"

class AuditLog(models.Model):
    # Nullable tenant for platform-wide/Super Admin actions
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, null=True, blank=True, related_name='audit_logs')
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='audit_logs')
    action = models.CharField(max_length=255)
    details = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - {self.action} at {self.timestamp}"
