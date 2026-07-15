import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'clinical_platform.settings')
django.setup()

from django.contrib.auth import get_user_model
from clinic.models import Tenant, Hospital, CustomUser, Patient, Doctor, Consultation, Prescription

User = get_user_model()

def provision():
    print("Provisioning Multi-Tenant Clinical Platform sample data...")
    
    # Create Super Admin if not exists
    if not User.objects.filter(username='superadmin').exists():
        User.objects.create_superuser('superadmin', 'admin@clinix.com', 'password123', role='SUPER_ADMIN')
        print("- Created Super Admin: superadmin / password123")
    else:
        print("- Super Admin already exists")

    # City General Tenant
    tenant_city, created = Tenant.objects.get_or_create(subdomain='city', defaults={'name': 'City General Hospital'})
    if created:
        Hospital.objects.create(
            tenant=tenant_city,
            name='City General Hospital',
            address='221B Baker St, London',
            phone_number='020-7946-0958',
            contact_email='admin@citygeneral.com'
        )
        print("- Created Tenant City General")
        
        # Users for City
        admin_city = User.objects.create_user('city_admin', 'admin@citygeneral.com', 'password123', tenant=tenant_city, role='HOSPITAL_ADMIN')
        recep_city = User.objects.create_user('city_recep', 'recep@citygeneral.com', 'password123', tenant=tenant_city, role='RECEPTIONIST')
        doc_city = User.objects.create_user('city_doctor', 'watson@citygeneral.com', 'password123', tenant=tenant_city, role='DOCTOR')
        
        doctor_watson = Doctor.objects.create(
            tenant=tenant_city,
            user=doc_city,
            name='John Watson',
            specialty='Cardiology',
            phone_number='020-7946-0950',
            email='watson@citygeneral.com'
        )
        print("  * Created staff for City: city_admin, city_recep, city_doctor (Dr. John Watson)")
        
        # Patients for City
        sherlock = Patient.objects.create(
            tenant=tenant_city,
            patient_id='PAT-1001',
            name='Sherlock Holmes',
            age=38,
            gender='Male',
            phone_number='020-7946-0100',
            address='221B Baker St, London',
            blood_group='O+',
            emergency_contact='Dr. John Watson (Flatmate)'
        )
        
        irene = Patient.objects.create(
            tenant=tenant_city,
            patient_id='PAT-1002',
            name='Irene Adler',
            age=35,
            gender='Female',
            phone_number='020-7946-0200',
            address='Briony Lodge, London',
            blood_group='A-',
            emergency_contact='Norton Godfrey (Husband)'
        )
        print("  * Created patients for City: Sherlock Holmes, Irene Adler")
        
        # Consultation for Sherlock
        consult = Consultation.objects.create(
            tenant=tenant_city,
            patient=sherlock,
            doctor=doctor_watson,
            symptoms="Chronic restlessness, high heart rate, excessive caffeine intake, and continuous smoking of pipe tobacco.",
            diagnosis="Nicotine Overdose & Fatigue",
            notes="Patient exhibits typical signs of exhaustion following a high-intensity investigation. Recommended complete rest for 48 hours and reduced tobacco consumption."
        )
        
        Prescription.objects.create(
            tenant=tenant_city,
            consultation=consult,
            patient=sherlock,
            doctor=doctor_watson,
            medicine_name="Nicotine Patch (21mg)",
            dosage="Apply 1 patch daily",
            frequency="Every morning",
            duration="14 days"
        )
        
        Prescription.objects.create(
            tenant=tenant_city,
            consultation=consult,
            patient=sherlock,
            doctor=doctor_watson,
            medicine_name="Melatonin (5mg)",
            dosage="1 tablet",
            frequency="At bedtime",
            duration="7 days"
        )
        print("  * Created consultation and prescriptions for Sherlock Holmes")
        
    # Metro Clinic Tenant
    tenant_metro, created = Tenant.objects.get_or_create(subdomain='metro', defaults={'name': 'Metro Medical Center'})
    if created:
        Hospital.objects.create(
            tenant=tenant_metro,
            name='Metro Medical Center',
            address='742 Evergreen Terrace, Springfield',
            phone_number='555-7334',
            contact_email='admin@metromedical.com'
        )
        print("- Created Tenant Metro Medical Center")
        
        # Users for Metro
        admin_metro = User.objects.create_user('metro_admin', 'admin@metromedical.com', 'password123', tenant=tenant_metro, role='HOSPITAL_ADMIN')
        recep_metro = User.objects.create_user('metro_recep', 'recep@metromedical.com', 'password123', tenant=tenant_metro, role='RECEPTIONIST')
        doc_metro = User.objects.create_user('metro_doctor', 'hibbert@metromedical.com', 'password123', tenant=tenant_metro, role='DOCTOR')
        
        doctor_hibbert = Doctor.objects.create(
            tenant=tenant_metro,
            user=doc_metro,
            name='Julius Hibbert',
            specialty='Pediatrics',
            phone_number='555-7330',
            email='hibbert@metromedical.com'
        )
        print("  * Created staff for Metro: metro_admin, metro_recep, metro_doctor (Dr. Julius Hibbert)")
        
        # Patients for Metro
        homer = Patient.objects.create(
            tenant=tenant_metro,
            patient_id='PAT-2001',
            name='Homer Simpson',
            age=42,
            gender='Male',
            phone_number='555-0199',
            address='742 Evergreen Terrace, Springfield',
            blood_group='B+',
            emergency_contact='Marge Simpson (Wife)'
        )
        print("  * Created patients for Metro: Homer Simpson")
        
        # Consultation for Homer
        consult_homer = Consultation.objects.create(
            tenant=tenant_metro,
            patient=homer,
            doctor=doctor_hibbert,
            symptoms="Chest pain, breathlessness, fatigue after walking short distances. Patient reports excessive donut consumption.",
            diagnosis="Mild Cardiovascular Strain",
            notes="Patient has elevated blood pressure and high cholesterol. Advised strict dietary changes, daily walks of 30 minutes, and complete cessation of donuts."
        )
        
        Prescription.objects.create(
            tenant=tenant_metro,
            consultation=consult_homer,
            patient=homer,
            doctor=doctor_hibbert,
            medicine_name="Atorvastatin (20mg)",
            dosage="1 tablet",
            frequency="Once daily at night",
            duration="30 days"
        )
        print("  * Created consultation and prescription for Homer Simpson")
        
    print("Sample data provisioned successfully!")

if __name__ == '__main__':
    provision()
