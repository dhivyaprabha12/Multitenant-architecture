import os
import uuid
import random
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Count
from django.http import JsonResponse, HttpResponseForbidden
from django.utils import timezone

from .models import Tenant, Hospital, CustomUser, Patient, Doctor, Consultation, Prescription, MedicalReport, ChatHistory, AuditLog
from .middleware import get_current_tenant_id

# Helper to log security and system actions
def log_action(user, action, details, tenant=None):
    AuditLog.objects.create(
        tenant=tenant or getattr(user, 'tenant', None),
        user=user,
        action=action,
        details=details
    )

# Authentication Views
def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
        
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        
        if user is not None:
            if user.role != 'SUPER_ADMIN' and user.tenant and not user.tenant.is_active:
                messages.error(request, "Your hospital account is suspended. Please contact the platform administrator.")
                return render(request, 'clinic/login.html')
                
            login(request, user)
            log_action(user, "User Login", f"Logged in successfully from session {request.session.session_key}")
            return redirect('dashboard')
        else:
            messages.error(request, "Invalid username or password.")
            
    return render(request, 'clinic/login.html')

def logout_view(request):
    if request.user.is_authenticated:
        log_action(request.user, "User Logout", "Logged out successfully")
        logout(request)
    return redirect('login')

# Dashboard routing based on user role
@login_required
def dashboard_view(request):
    role = request.user.role
    if role == 'SUPER_ADMIN':
        return redirect('superadmin_dashboard')
    elif role == 'HOSPITAL_ADMIN':
        return redirect('hospitaladmin_dashboard')
    elif role == 'RECEPTIONIST':
        return redirect('receptionist_dashboard')
    elif role == 'DOCTOR':
        return redirect('doctor_dashboard')
    else:
        messages.error(request, "Account role is not recognized.")
        return redirect('login')

# --- AJAX: Check username / subdomain availability ---
@login_required
def check_field_availability(request):
    """Returns JSON {available: bool} for username or subdomain uniqueness checks."""
    if request.user.role != 'SUPER_ADMIN':
        return JsonResponse({'error': 'Forbidden'}, status=403)
    field = request.GET.get('field')  # 'username' or 'subdomain'
    value = request.GET.get('value', '').strip()
    if not field or not value:
        return JsonResponse({'available': False, 'error': 'Missing params'}, status=400)
    if field == 'username':
        taken = CustomUser.objects.filter(username=value).exists()
    elif field == 'subdomain':
        taken = Tenant.objects.filter(subdomain=value.lower()).exists()
    else:
        return JsonResponse({'error': 'Invalid field'}, status=400)
    return JsonResponse({'available': not taken})


# --- 1. SUPER ADMIN DASHBOARD ---
@login_required
def superadmin_dashboard(request):
    if request.user.role != 'SUPER_ADMIN':
        return HttpResponseForbidden("Access Denied: Super Admin only.")
        
    tenants = Tenant.objects.all().annotate(
        user_count=Count('users', distinct=True),
        patient_count=Count('patient', distinct=True)
    )
    
    # Platform Analytics
    total_hospitals = tenants.count()
    active_hospitals = tenants.filter(is_active=True).count()
    total_users = CustomUser.objects.exclude(role='SUPER_ADMIN').count()
    total_patients = Patient.unfiltered.count()
    total_ai_queries = ChatHistory.unfiltered.count()
    
    audit_logs = AuditLog.objects.all().order_by('-timestamp')[:50]
    
    # Process Tenant Creation
    form_data = {}   # holds repopulated form data when there is a validation error
    reopen_modal = False

    if request.method == 'POST' and 'create_tenant' in request.POST:
        name           = request.POST.get('name', '').strip()
        subdomain      = request.POST.get('subdomain', '').lower().strip()
        address        = request.POST.get('address', '').strip()
        phone          = request.POST.get('phone_number', '').strip()
        email          = request.POST.get('contact_email', '').strip()
        admin_username = request.POST.get('admin_username', '').strip()
        admin_password = request.POST.get('admin_password', '')
        admin_email    = request.POST.get('admin_email', '').strip()

        # Stash the values so the template can repopulate on error
        form_data = {
            'name': name, 'subdomain': subdomain, 'address': address,
            'phone_number': phone, 'contact_email': email,
            'admin_username': admin_username, 'admin_email': admin_email,
        }

        error = None
        if not name or not subdomain or not admin_username or not admin_password:
            error = "All required fields must be filled in."
        elif Tenant.objects.filter(subdomain=subdomain).exists():
            error = f"Subdomain '{subdomain}' is already taken. Choose a different subdomain."
        elif CustomUser.objects.filter(username=admin_username).exists():
            error = f"Username '{admin_username}' is already taken. Choose a different admin username."

        if error:
            messages.error(request, error)
            reopen_modal = True          # tell the template to re-open the modal
        else:
            try:
                with transaction.atomic():
                    tenant = Tenant.objects.create(name=name, subdomain=subdomain)
                    Hospital.objects.create(
                        tenant=tenant,
                        name=name,
                        address=address or '',
                        phone_number=phone or '',
                        contact_email=email or ''
                    )
                    CustomUser.objects.create_user(
                        username=admin_username,
                        password=admin_password,
                        email=admin_email,
                        tenant=tenant,
                        role='HOSPITAL_ADMIN'
                    )
                    log_action(request.user, "Tenant Created",
                               f"Created tenant {name} (subdomain: {subdomain}), admin: {admin_username}")
                    messages.success(request,
                        f"✓ Hospital '{name}' provisioned successfully!  "
                        f"Admin login → username: {admin_username}  |  password: {admin_password}")
                    return redirect('superadmin_dashboard')   # PRG only on success
            except Exception as e:
                messages.error(request, f"Unexpected error while creating hospital: {str(e)}")
                reopen_modal = True

    context = {
        'tenants': tenants,
        'total_hospitals': total_hospitals,
        'active_hospitals': active_hospitals,
        'total_users': total_users,
        'total_patients': total_patients,
        'total_ai_queries': total_ai_queries,
        'audit_logs': audit_logs,
        'reopen_modal': reopen_modal,
        'form_data': form_data,
    }
    return render(request, 'clinic/superadmin_dashboard.html', context)

@login_required
def toggle_tenant_status(request, tenant_id):
    if request.user.role != 'SUPER_ADMIN':
        return HttpResponseForbidden("Access Denied")
        
    tenant = get_object_or_404(Tenant, id=tenant_id)
    tenant.is_active = not tenant.is_active
    tenant.save()
    
    status_str = "activated" if tenant.is_active else "suspended"
    log_action(request.user, "Tenant Status Updated", f"Tenant {tenant.name} was {status_str}")
    messages.success(request, f"Hospital tenant '{tenant.name}' has been {status_str}.")
    return redirect('superadmin_dashboard')


# --- 2. HOSPITAL ADMIN DASHBOARD ---
@login_required
def hospitaladmin_dashboard(request):
    if request.user.role != 'HOSPITAL_ADMIN':
        return HttpResponseForbidden("Access Denied: Hospital Admin only.")
        
    tenant = request.user.tenant
    hospital = tenant.hospital
    
    # Manage Users for this Tenant
    users = CustomUser.objects.filter(tenant=tenant).exclude(id=request.user.id)
    
    patients_count = Patient.objects.count()
    doctors_count = Doctor.objects.count()
    consultations_count = Consultation.objects.count()
    
    if request.method == 'POST' and 'create_user' in request.POST:
        username = request.POST.get('username')
        password = request.POST.get('password')
        email = request.POST.get('email')
        role = request.POST.get('role')
        name = request.POST.get('name')
        
        # Additional doctor fields if role is doctor
        specialty = request.POST.get('specialty')
        phone = request.POST.get('phone')
        
        if CustomUser.objects.filter(username=username).exists():
            messages.error(request, "Username already exists.")
        else:
            try:
                with transaction.atomic():
                    # Create User
                    new_user = CustomUser.objects.create_user(
                        username=username,
                        password=password,
                        email=email,
                        tenant=tenant,
                        role=role
                    )
                    # If doctor, create Doctor profile
                    if role == 'DOCTOR':
                        Doctor.objects.create(
                            tenant=tenant,
                            user=new_user,
                            name=name,
                            specialty=specialty or 'General Medicine',
                            phone_number=phone or '',
                            email=email
                        )
                    log_action(request.user, "User Created", f"Created {role} user {username} for tenant {tenant.name}")
                    messages.success(request, f"User '{username}' created successfully.")
            except Exception as e:
                messages.error(request, f"Error creating user: {str(e)}")
            return redirect('hospitaladmin_dashboard')
            
    context = {
        'hospital': hospital,
        'users': users,
        'patients_count': patients_count,
        'doctors_count': doctors_count,
        'consultations_count': consultations_count,
    }
    return render(request, 'clinic/hospitaladmin_dashboard.html', context)


# --- 3. RECEPTIONIST PANEL ---
@login_required
def receptionist_dashboard(request):
    if request.user.role != 'RECEPTIONIST':
        return HttpResponseForbidden("Access Denied: Receptionist only.")
        
    tenant = request.user.tenant
    query = request.GET.get('q', '')
    
    # Filter patients by search query (isolated to current tenant automatically via TenantManager)
    if query:
        patients = Patient.objects.filter(
            Q(name__icontains=query) | 
            Q(patient_id__icontains=query) | 
            Q(phone_number__icontains=query)
        ).order_by('-registration_date')
    else:
        patients = Patient.objects.all().order_by('-registration_date')
        
    # Process Patient Registration
    if request.method == 'POST' and 'register_patient' in request.POST:
        name = request.POST.get('name')
        age = request.POST.get('age')
        gender = request.POST.get('gender')
        phone = request.POST.get('phone_number')
        address = request.POST.get('address')
        blood_group = request.POST.get('blood_group')
        emergency_contact = request.POST.get('emergency_contact')
        
        # Auto-generate unique Patient ID
        patient_count = Patient.objects.count()
        patient_id = f"PAT-{random.randint(1000, 9999)}-{patient_count + 1}"
        
        try:
            Patient.objects.create(
                tenant=tenant,
                patient_id=patient_id,
                name=name,
                age=age,
                gender=gender,
                phone_number=phone,
                address=address,
                blood_group=blood_group,
                emergency_contact=emergency_contact
            )
            log_action(request.user, "Patient Registered", f"Registered new patient {name} ({patient_id})")
            messages.success(request, f"Patient '{name}' registered successfully with ID: {patient_id}")
        except Exception as e:
            messages.error(request, f"Error registering patient: {str(e)}")
    # For each patient, fetch the latest pending consultation (diagnosis is blank) to display which doctor is assigned
    patients_list = list(patients)
    for p in patients_list:
        pending_con = Consultation.objects.filter(
            patient=p,
            diagnosis=''
        ).order_by('-visit_date', '-id').first()
        p.assigned_doctor = pending_con.doctor if pending_con else None

    doctors = Doctor.objects.all().order_by('name')
    
    context = {
        'patients': patients_list,
        'query': query,
        'doctors': doctors,
    }
    return render(request, 'clinic/receptionist_dashboard.html', context)

@login_required
def receptionist_edit_patient(request, patient_id):
    if request.user.role != 'RECEPTIONIST':
        return HttpResponseForbidden("Access Denied")
        
    patient = get_object_or_404(Patient, id=patient_id)
    
    if request.method == 'POST':
        patient.name = request.POST.get('name')
        patient.age = request.POST.get('age')
        patient.gender = request.POST.get('gender')
        patient.phone_number = request.POST.get('phone_number')
        patient.address = request.POST.get('address')
        patient.blood_group = request.POST.get('blood_group')
        patient.emergency_contact = request.POST.get('emergency_contact')
        patient.save()
        
        log_action(request.user, "Patient Updated", f"Updated details for patient {patient.name} ({patient.patient_id})")
        messages.success(request, f"Patient '{patient.name}' details updated successfully.")
        return redirect('receptionist_dashboard')
        
    context = {
        'patient': patient,
    }
    return render(request, 'clinic/edit_patient.html', context)

@login_required
def receptionist_assign_doctor(request, patient_id):
    if request.user.role != 'RECEPTIONIST':
        return HttpResponseForbidden("Access Denied: Receptionist only.")
        
    patient = get_object_or_404(Patient, id=patient_id)
    
    if request.method == 'POST':
        doctor_id = request.POST.get('doctor_id')
        symptoms = request.POST.get('symptoms', '').strip()
        
        doctor = get_object_or_404(Doctor, id=doctor_id)
        
        try:
            Consultation.objects.create(
                tenant=request.user.tenant,
                patient=patient,
                doctor=doctor,
                symptoms=symptoms,
                diagnosis='',
                notes=''
            )
            log_action(request.user, "Doctor Assigned", f"Assigned Dr. {doctor.name} to patient {patient.name}")
            messages.success(request, f"Successfully assigned Dr. {doctor.name} to patient {patient.name}.")
        except Exception as e:
            messages.error(request, f"Error assigning doctor: {str(e)}")
            
    return redirect('receptionist_dashboard')


# --- 4. DOCTOR PANEL ---
@login_required
def doctor_dashboard(request):
    if request.user.role != 'DOCTOR':
        return HttpResponseForbidden("Access Denied: Doctors only.")
        
    tenant = request.user.tenant
    # Get doctor profile
    doctor = get_object_or_404(Doctor, user=request.user)
    
    query = request.GET.get('q', '')
    if query:
        patients = Patient.objects.filter(
            Q(name__icontains=query) | 
            Q(patient_id__icontains=query)
        ).filter(consultations__doctor=doctor).distinct().order_by('name')
    else:
        patients = Patient.objects.filter(consultations__doctor=doctor).distinct().order_by('name')
        
    # Get recent consultations for this doctor specifically
    recent_consultations = Consultation.objects.filter(doctor=doctor).order_by('-visit_date')[:10]
    
    # Get pending/assigned consultations for this doctor specifically
    pending_consultations = Consultation.objects.filter(
        doctor=doctor,
        diagnosis=''
    ).order_by('-visit_date')
    
    context = {
        'doctor': doctor,
        'patients': patients,
        'recent_consultations': recent_consultations,
        'pending_consultations': pending_consultations,
        'query': query,
    }
    return render(request, 'clinic/doctor_dashboard.html', context)

@login_required
def patient_timeline(request, patient_pk):
    if request.user.role not in ['DOCTOR', 'RECEPTIONIST']:
        return HttpResponseForbidden("Access Denied")
        
    patient = get_object_or_404(Patient, pk=patient_pk)
    
    consultations = Consultation.objects.filter(patient=patient).order_by('-visit_date', '-id')
    reports = MedicalReport.objects.filter(patient=patient).order_by('-uploaded_at')
    doctors = Doctor.objects.all().order_by('name')
    
    context = {
        'patient': patient,
        'consultations': consultations,
        'reports': reports,
        'doctors': doctors,
    }
    return render(request, 'clinic/patient_timeline.html', context)

@login_required
def add_consultation(request, patient_pk):
    if request.user.role != 'DOCTOR':
        return HttpResponseForbidden("Access Denied")
        
    patient = get_object_or_404(Patient, pk=patient_pk)
    doctor = get_object_or_404(Doctor, user=request.user)
    
    if request.method == 'POST':
        symptoms = request.POST.get('symptoms')
        diagnosis = request.POST.get('diagnosis')
        notes = request.POST.get('notes')
        follow_up_date = request.POST.get('follow_up_date') or None
        
        # Prescriptions details (dynamic lists)
        medicine_names = request.POST.getlist('medicine_name[]')
        dosages = request.POST.getlist('dosage[]')
        frequencies = request.POST.getlist('frequency[]')
        durations = request.POST.getlist('duration[]')
        
        try:
            with transaction.atomic():
                consultation = Consultation.objects.create(
                    tenant=request.user.tenant,
                    patient=patient,
                    doctor=doctor,
                    symptoms=symptoms,
                    diagnosis=diagnosis,
                    notes=notes,
                    follow_up_date=follow_up_date
                )
                
                # Create prescriptions linked to this consultation
                for i in range(len(medicine_names)):
                    med_name = medicine_names[i].strip()
                    if med_name:
                        Prescription.objects.create(
                            tenant=request.user.tenant,
                            consultation=consultation,
                            patient=patient,
                            doctor=doctor,
                            medicine_name=med_name,
                            dosage=dosages[i] if i < len(dosages) else '',
                            frequency=frequencies[i] if i < len(frequencies) else '',
                            duration=durations[i] if i < len(durations) else ''
                        )
                
                log_action(request.user, "Consultation Added", f"Added consultation & prescriptions for {patient.name}")
                messages.success(request, f"Consultation recorded successfully.")
                return redirect('patient_timeline', patient_pk=patient.pk)
        except Exception as e:
            messages.error(request, f"Error saving consultation: {str(e)}")
            
    return render(request, 'clinic/add_consultation.html', {'patient': patient})

@login_required
def complete_consultation(request, consultation_id):
    if request.user.role != 'DOCTOR':
        return HttpResponseForbidden("Access Denied")
        
    consultation = get_object_or_404(Consultation, id=consultation_id)
    doctor = get_object_or_404(Doctor, user=request.user)
    
    # Ensure doctor is only completing their own consultation
    if consultation.doctor != doctor:
        return HttpResponseForbidden("Access Denied: This consultation is assigned to another doctor.")
        
    patient = consultation.patient
    
    if request.method == 'POST':
        symptoms = request.POST.get('symptoms')
        diagnosis = request.POST.get('diagnosis')
        notes = request.POST.get('notes')
        follow_up_date = request.POST.get('follow_up_date') or None
        
        # Prescriptions details (dynamic lists)
        medicine_names = request.POST.getlist('medicine_name[]')
        dosages = request.POST.getlist('dosage[]')
        frequencies = request.POST.getlist('frequency[]')
        durations = request.POST.getlist('duration[]')
        
        try:
            with transaction.atomic():
                consultation.symptoms = symptoms
                consultation.diagnosis = diagnosis
                consultation.notes = notes
                consultation.follow_up_date = follow_up_date
                consultation.save()
                
                # Delete any existing prescriptions for this consultation to avoid duplicates on re-submit
                Prescription.objects.filter(consultation=consultation).delete()
                
                # Create prescriptions linked to this consultation
                for i in range(len(medicine_names)):
                    med_name = medicine_names[i].strip()
                    if med_name:
                        Prescription.objects.create(
                            tenant=request.user.tenant,
                            consultation=consultation,
                            patient=patient,
                            doctor=doctor,
                            medicine_name=med_name,
                            dosage=dosages[i] if i < len(dosages) else '',
                            frequency=frequencies[i] if i < len(frequencies) else '',
                            duration=durations[i] if i < len(durations) else ''
                        )
                
                log_action(request.user, "Consultation Completed", f"Completed consultation & prescriptions for {patient.name}")
                messages.success(request, f"Consultation for {patient.name} completed successfully.")
                return redirect('patient_timeline', patient_pk=patient.pk)
        except Exception as e:
            messages.error(request, f"Error completing consultation: {str(e)}")
            
    return render(request, 'clinic/complete_consultation.html', {
        'consultation': consultation,
        'patient': patient
    })

@login_required
def upload_report(request, patient_pk):
    if request.user.role != 'DOCTOR':
        return HttpResponseForbidden("Access Denied")
        
    patient = get_object_or_404(Patient, pk=patient_pk)
    
    if request.method == 'POST' and request.FILES.get('report_file'):
        report_type = request.POST.get('report_type')
        description = request.POST.get('description')
        report_file = request.FILES.get('report_file')
        
        try:
            MedicalReport.objects.create(
                tenant=request.user.tenant,
                patient=patient,
                report_type=report_type,
                file=report_file,
                description=description
            )
            log_action(request.user, "Report Uploaded", f"Uploaded {report_type} report for {patient.name}")
            messages.success(request, "Medical report uploaded successfully.")
        except Exception as e:
            messages.error(request, f"Error uploading report: {str(e)}")
            
    return redirect('patient_timeline', patient_pk=patient.pk)
