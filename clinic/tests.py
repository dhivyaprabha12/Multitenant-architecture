import uuid
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import Tenant, Hospital, Patient, Doctor, Consultation, Prescription, MedicalReport
from .middleware import set_current_tenant_id, clear_current_tenant_id
from .views_ai import execute_query_plan

User = get_user_model()

class MultiTenantSecurityTestCase(TestCase):
    def setUp(self):
        # Create Tenant A
        self.tenant_a = Tenant.objects.create(name="City Hospital", subdomain="city")
        self.hospital_a = Hospital.objects.create(
            tenant=self.tenant_a,
            name="City Hospital",
            address="123 City Rd",
            phone_number="555-0100",
            contact_email="admin@city.com"
        )
        
        # Create Tenant B
        self.tenant_b = Tenant.objects.create(name="Metro Clinic", subdomain="metro")
        self.hospital_b = Hospital.objects.create(
            tenant=self.tenant_b,
            name="Metro Clinic",
            address="456 Metro Ave",
            phone_number="555-0200",
            contact_email="admin@metro.com"
        )

        # Create Custom Users
        self.doc_user_a = User.objects.create_user(
            username="doc_a", password="password123", email="doc_a@city.com", tenant=self.tenant_a, role="DOCTOR"
        )
        self.doc_user_b = User.objects.create_user(
            username="doc_b", password="password123", email="doc_b@metro.com", tenant=self.tenant_b, role="DOCTOR"
        )

        # Create Doctor profiles
        self.doctor_a = Doctor.objects.create(
            tenant=self.tenant_a, user=self.doc_user_a, name="Alice", specialty="Cardiology", email="doc_a@city.com"
        )
        self.doctor_b = Doctor.objects.create(
            tenant=self.tenant_b, user=self.doc_user_b, name="Bob", specialty="Pediatrics", email="doc_b@metro.com"
        )

        # Create Patient for Tenant A
        self.patient_a = Patient.objects.create(
            tenant=self.tenant_a,
            patient_id="PAT-A1",
            name="John Doe A",
            age=30,
            gender="Male",
            phone_number="555-1111",
            address="Street A",
            blood_group="O+",
            emergency_contact="None"
        )

        # Create Patient for Tenant B
        self.patient_b = Patient.objects.create(
            tenant=self.tenant_b,
            patient_id="PAT-B1",
            name="John Doe B",
            age=40,
            gender="Male",
            phone_number="555-2222",
            address="Street B",
            blood_group="A+",
            emergency_contact="None"
        )

    def tearDown(self):
        clear_current_tenant_id()

    def test_tenant_isolation_orm_level(self):
        """Verify that when a tenant is set in the thread context, queries automatically isolate data"""
        # Active context: Tenant A
        set_current_tenant_id(self.tenant_a.id)
        
        # Patient A should be visible, Patient B should not
        patients = Patient.objects.all()
        self.assertEqual(patients.count(), 1)
        self.assertEqual(patients.first().id, self.patient_a.id)
        
        # Trying to fetch patient B directly should yield empty or throw
        self.assertFalse(Patient.objects.filter(id=self.patient_b.id).exists())

        # Active context: Tenant B
        set_current_tenant_id(self.tenant_b.id)
        
        # Patient B should be visible, Patient A should not
        patients = Patient.objects.all()
        self.assertEqual(patients.count(), 1)
        self.assertEqual(patients.first().id, self.patient_b.id)
        self.assertFalse(Patient.objects.filter(id=self.patient_a.id).exists())

        # Verify unfiltered manager bypasses isolation
        self.assertEqual(Patient.unfiltered.count(), 2)

    def test_safe_query_plan_executor(self):
        """Verify that dynamic JSON query plans execute successfully and enforce tenant isolation"""
        # Formulate query plan targeting Patient
        plan = {
            "target_model": "Patient",
            "filters": [
                {"field": "name", "operator": "icontains", "value": "John"}
            ],
            "ordering": ["-id"],
            "limit": 10
        }
        
        # Run under Tenant A context
        results, err = execute_query_plan(plan, self.tenant_a.id)
        self.assertNil = err is None
        self.assertTrue(self.assertNil)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, self.patient_a.id)

        # Run under Tenant B context
        results, err = execute_query_plan(plan, self.tenant_b.id)
        self.assertTrue(err is None)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, self.patient_b.id)

    def test_invalid_fields_in_query_plan(self):
        """Verify that incorrect model fields are caught gracefully and do not crash the runner"""
        plan = {
            "target_model": "Patient",
            "filters": [
                {"field": "non_existent_field", "operator": "exact", "value": "some_value"}
            ],
            "ordering": [],
            "limit": 10
        }
        
        results, err = execute_query_plan(plan, self.tenant_a.id)
        self.assertIsNotNone(err)
        self.assertIn("Django ORM error", err)
        self.assertEqual(len(results), 0)
