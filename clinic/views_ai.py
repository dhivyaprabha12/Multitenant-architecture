import os
import json
import uuid
import datetime
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.db.models import Q
from django.core.exceptions import ObjectDoesNotExist

# Import models
from .models import Tenant, Hospital, CustomUser, Patient, Doctor, Consultation, Prescription, MedicalReport, ChatHistory, AuditLog
from .views import log_action

# AI imports
from sentence_transformers import SentenceTransformer
import qdrant_client
from qdrant_client.models import Distance, VectorParams, PointStruct
from groq import Groq

# Schema Metadata definitions for RAG
SCHEMA_METADATA = [
    {
        "name": "Patient",
        "description": "Stores patient registration info, demographics, age, gender, address, and blood group.",
        "fields": "patient_id (unique text ID), name, age, gender (Male/Female/Other), phone_number, address, blood_group, emergency_contact, registration_date (DateField).",
        "relationships": "Linked to Consultations, Prescriptions, MedicalReports via patient field.",
        "keywords": "patient details, patient age, search patient, patient blood group, patient phone, gender, name, emergency contact"
    },
    {
        "name": "Doctor",
        "description": "Stores doctor profiles, user accounts, and specialties.",
        "fields": "user (FK to CustomUser), name, specialty, phone_number, email.",
        "relationships": "Linked to Consultations and Prescriptions as the attending doctor.",
        "keywords": "doctor name, doctor specialty, doctor phone, doctor email, specialty"
    },
    {
        "name": "Consultation",
        "description": "Stores clinical visits details: symptoms, diagnosis, clinical notes, and follow-up dates.",
        "fields": "id (UUID PK), patient (FK to Patient), doctor (FK to Doctor), visit_date (DateField), symptoms (text), diagnosis (text), notes (text), follow_up_date (DateField).",
        "relationships": "Linked to Patient and Doctor. Has many Prescriptions via prescription.consultation field.",
        "keywords": "consultation history, diagnosis, symptoms, clinical notes, patient visits, last visit, follow up date, diagnosis, notes"
    },
    {
        "name": "Prescription",
        "description": "Stores prescribed medicine details, dosages, frequencies, and durations linked to a consultation.",
        "fields": "consultation (FK to Consultation), patient (FK to Patient), doctor (FK to Doctor), medicine_name, dosage, frequency, duration.",
        "relationships": "Linked to Consultation, Patient, and Doctor.",
        "keywords": "medicines, drugs, prescription history, dosage, medication, dose, duration, prescribed, tablets, pills"
    },
    {
        "name": "MedicalReport",
        "description": "Stores uploaded medical files (PDFs, blood tests, scans, X-rays).",
        "fields": "patient (FK to Patient), report_type (Blood Test / Scan / X-Ray / PDF / Other), file, description, uploaded_at (DateTimeField).",
        "relationships": "Linked to Patient.",
        "keywords": "medical report, blood test, scan, X-Ray, laboratory report, pdf, report description, file upload, lab test"
    }
]

# Thread-safe lazy loaded models and clients
_embedding_model = None
_qdrant_client = None

def get_embedding_model():
    global _embedding_model
    if _embedding_model is None:
        # Load local lightweight embedding model (produces 384d vectors)
        _embedding_model = SentenceTransformer('all-MiniLM-L6-v2')
    return _embedding_model

def get_qdrant_client():
    global _qdrant_client
    if _qdrant_client is None:
        qdrant_url = os.getenv("QDRANT_URL")
        qdrant_host = os.getenv("QDRANT_HOST", ":memory:")
        qdrant_api_key = os.getenv("QDRANT_API_KEY")
        
        # Check if QDRANT_HOST looks like a URL (Qdrant Cloud endpoint)
        if qdrant_host.startswith("http://") or qdrant_host.startswith("https://") or "qdrant.io" in qdrant_host:
            _qdrant_client = qdrant_client.QdrantClient(
                url=qdrant_host,
                api_key=qdrant_api_key
            )
        elif qdrant_url:
            _qdrant_client = qdrant_client.QdrantClient(
                url=qdrant_url,
                api_key=qdrant_api_key
            )
        elif qdrant_host == ":memory:":
            _qdrant_client = qdrant_client.QdrantClient(":memory:")
        else:
            try:
                port = int(os.getenv("QDRANT_PORT", "6333"))
            except (TypeError, ValueError):
                port = 6333
            _qdrant_client = qdrant_client.QdrantClient(host=qdrant_host, port=port)
    return _qdrant_client

def ensure_schema_indexed():
    """Lazily initialize the Qdrant memory collection and upload schema metadata"""
    client = get_qdrant_client()
    try:
        collections = client.get_collections().collections
        collection_names = [c.name for c in collections]
    except Exception:
        collection_names = []

    if 'schema_metadata' not in collection_names:
        client.create_collection(
            collection_name='schema_metadata',
            vectors_config=VectorParams(size=384, distance=Distance.COSINE),
        )
        
        embed_model = get_embedding_model()
        points = []
        for i, schema in enumerate(SCHEMA_METADATA):
            text = f"Model: {schema['name']}\nDescription: {schema['description']}\nFields: {schema['fields']}\nRelationships: {schema['relationships']}\nKeywords: {schema['keywords']}"
            vector = embed_model.encode(text).tolist()
            points.append(PointStruct(
                id=i,
                vector=vector,
                payload=schema
            ))
        
        client.upsert(
            collection_name='schema_metadata',
            points=points
        )

# Safe ORM execution helper
def execute_query_plan(plan, tenant_id, doctor=None):
    model_name = plan.get('target_model')
    filters_list = plan.get('filters', [])
    ordering = plan.get('ordering', [])
    limit = plan.get('limit', 10)
    
    if not model_name:
        return [], "No database query needed or query plan was empty."
        
    model_map = {
        'Patient': Patient,
        'Doctor': Doctor,
        'Consultation': Consultation,
        'Prescription': Prescription,
        'MedicalReport': MedicalReport
    }
    
    if model_name not in model_map:
        return [], f"Invalid target model '{model_name}'"
        
    model = model_map[model_name]
    
    # Construct filters dynamically
    # Enforce tenant isolation: always filter by active tenant_id!
    filter_kwargs = {'tenant_id': tenant_id}
    
    for f in filters_list:
        field = f.get('field')
        value = f.get('value')
        operator = f.get('operator', 'exact')
        
        if not field:
            continue
            
        # Format field lookup
        if operator == 'exact':
            lookup = field
        elif operator == 'isnull':
            lookup = f"{field}__isnull"
            value = str(value).lower() == 'true'
        else:
            lookup = f"{field}__{operator}"
            
        filter_kwargs[lookup] = value
        
    try:
        # Run query and enforce doctor isolation if doctor is present
        if model_name == 'Patient' and doctor:
            # Only patients who have consultations with this doctor
            qs = model.objects.filter(consultations__doctor=doctor).distinct().filter(**filter_kwargs)
        elif model_name == 'Consultation' and doctor:
            # Only consultations by this doctor
            qs = model.objects.filter(doctor=doctor).filter(**filter_kwargs)
        elif model_name == 'Prescription' and doctor:
            # Only prescriptions written by this doctor
            qs = model.objects.filter(doctor=doctor).filter(**filter_kwargs)
        elif model_name == 'MedicalReport' and doctor:
            # Only medical reports of patients who have had consultations with this doctor
            qs = model.objects.filter(patient__consultations__doctor=doctor).distinct().filter(**filter_kwargs)
        else:
            qs = model.objects.filter(**filter_kwargs)
        
        if ordering:
            qs = qs.order_by(*ordering)
            
        if limit:
            qs = qs[:limit]
            
        return list(qs), None
    except Exception as e:
        return [], f"Django ORM error: {str(e)}"

# Serialize query results to text for the LLM context
def serialize_results(results, model_name):
    if not results:
        return "No matching database records found."
        
    output = []
    for index, obj in enumerate(results, 1):
        if model_name == 'Patient':
            output.append(f"{index}. Patient ID: {obj.patient_id}, Name: {obj.name}, Age: {obj.age}, Gender: {obj.gender}, Blood Group: {obj.blood_group}, Emergency Contact: {obj.emergency_contact}")
        elif model_name == 'Doctor':
            output.append(f"{index}. Doctor: {obj.name}, Specialty: {obj.specialty}, Email: {obj.email}")
        elif model_name == 'Consultation':
            output.append(f"{index}. Consultation on {obj.visit_date}: Patient: {obj.patient.name}, Diagnosis: {obj.diagnosis}, Symptoms: {obj.symptoms}, Notes: {obj.notes}, Follow-up Date: {obj.follow_up_date}")
        elif model_name == 'Prescription':
            output.append(f"{index}. Prescription: Medicine: {obj.medicine_name}, Dosage: {obj.dosage}, Frequency: {obj.frequency}, Duration: {obj.duration} (Patient: {obj.patient.name}, Doctor: {obj.doctor.name})")
        elif model_name == 'MedicalReport':
            output.append(f"{index}. Medical Report ({obj.report_type}) uploaded on {obj.uploaded_at.strftime('%Y-%m-%d')}: Description: {obj.description}, File Link: {obj.file.url if obj.file else 'None'}")
            
    return "\n".join(output)

# --- AI ASSISTANT PANEL AND ENDPOINTS ---

@login_required
def ai_assistant_view(request):
    """Render the AI Chat Interface for doctors"""
    if request.user.role != 'DOCTOR':
        return HttpResponseForbidden("Access Denied: AI Assistant is only available for Doctors.")
        
    doctor = get_object_or_404(Doctor, user=request.user)
    
    # Check if a patient pk was passed as context
    active_patient = None
    patient_id = request.GET.get('patient')
    if patient_id:
        active_patient = get_object_or_404(Patient, pk=patient_id)
        
    # Load past chats for this doctor
    chat_history = ChatHistory.objects.filter(doctor=doctor).order_by('-created_at')[:30]
    # Reverse to show chronologically in chat
    chat_history = list(chat_history)[::-1]
    
    context = {
        'doctor': doctor,
        'active_patient': active_patient,
        'chat_history': chat_history,
    }
    return render(request, 'clinic/ai_assistant.html', context)

@login_required
@csrf_exempt  # AJAX post
def ai_chat_endpoint(request):
    """Handle AJAX questions from Doctor Panel, run RAG, execute ORM, and return reply"""
    if request.user.role != 'DOCTOR':
        return JsonResponse({'error': 'Unauthorized'}, status=403)
        
    if request.method != 'POST':
        return JsonResponse({'error': 'POST request required'}, status=400)
        
    try:
        data = json.loads(request.body)
    except Exception:
        data = request.POST
        
    user_query = data.get('query', '').strip()
    patient_pk = data.get('patient_pk') # Optional active patient context
    
    if not user_query:
        return JsonResponse({'error': 'Query is empty'}, status=400)
        
    doctor = get_object_or_404(Doctor, user=request.user)
    tenant_id = request.user.tenant.id
    
    # 1. Active Patient context setup
    patient_name = "None"
    patient_id = "None"
    if patient_pk:
        try:
            p = Patient.objects.get(pk=patient_pk)
            patient_name = p.name
            patient_id = p.patient_id
        except ObjectDoesNotExist:
            patient_pk = None
            
    # 2. RAG: Search Qdrant for relevant schema metadata
    ensure_schema_indexed()
    from typing import Any
    qdrant: Any = get_qdrant_client()
    embed_model = get_embedding_model()
    
    query_vector = embed_model.encode(user_query).tolist()
    rag_results = qdrant.query_points(
        collection_name='schema_metadata',
        query=query_vector,
        limit=3
    ).points
    
    schema_context = ""
    for item in rag_results:
        payload = item.payload
        schema_context += f"Model Name: {payload['name']}\nDescription: {payload['description']}\nFields: {payload['fields']}\nRelationships: {payload['relationships']}\n\n"
        
    # 3. Call Groq to generate a JSON query plan
    # 3. Call Groq to generate a JSON query plan
    primary_key = os.getenv('GROQ_API_KEY_PRIMARY', os.getenv('GROQ_API_KEY'))
    backup_key = os.getenv('GROQ_API_KEY_BACKUP')
    
    keys = [k for k in [primary_key, backup_key] if k and not k.startswith("gsk_mock")]
    
    if not keys:
        # Return fallback mock response if Groq API is not configured
        fallback_msg = "[Local Demo Mode: Groq API Key not set in .env] Here is a mock response. In production, this parses your query, retrieves Qdrant metadata, runs Django ORM, and replies."
        ChatHistory.objects.create(
            tenant=request.user.tenant,
            doctor=doctor,
            query=user_query,
            response=fallback_msg
        )
        return JsonResponse({
            'query_plan': {'target_model': 'Mock', 'filters': []},
            'results': 'Mock results mode',
            'response': fallback_msg
        })
        
    # Format planner instructions
    planner_system_prompt = f"""You are an AI-powered Clinical Database query planner for a Django-based hospital platform.
Your job is to translate a doctor's natural language question into a structured JSON query plan that will be executed using Django's ORM on the backend.

Available models and their schemas based on semantic retrieval:
{schema_context}

Current Date/Time context: {datetime.date.today()}
Active Tenant ID: {tenant_id}

Current Attending Doctor context (logged-in user):
Doctor Name: {doctor.name}
Doctor DB PK: {doctor.pk}

If the doctor asks about "my patients", "my consultations", "prescriptions I wrote", etc., you MUST filter using the attending doctor's DB PK on the 'doctor' ForeignKey field. For example:
{{"field": "doctor", "operator": "exact", "value": {doctor.pk}}}

If the doctor's query references a specific patient (e.g. "this patient", "his visits", "her diagnoses", "prescriptions"), you MUST filter using the current patient context:
Patient Name: {patient_name}
Patient ID: {patient_id}
Patient DB PK: {patient_pk}

When filtering by the active patient on models like Consultation, Prescription, or MedicalReport, always filter by the ForeignKey field 'patient' using the database primary key 'patient_pk' (integer value: {patient_pk or 'null'}). For example:
{{"field": "patient", "operator": "exact", "value": {patient_pk or 'null'}}}

CRITICAL CONSTRAINTS:
1. You must ONLY output a JSON query plan. Do not include any explanation, markdown formatting outside of a JSON block, or conversational filler.
2. Ensure all fields used in filters are exact matches to the model fields described in the schemas.
3. Do NOT generate SQL or Python code.
4. Enforce tenant isolation: Do not include tenant_id in filters list, as the backend ORM runner automatically appends the active tenant filter.
5. If the user query is conversational and does not require database querying, return an empty target_model (i.e. "").

JSON FORMAT STRUCTURE:
{{
  "target_model": "Patient | Doctor | Consultation | Prescription | MedicalReport",
  "filters": [
    {{
      "field": "field_name", 
      "operator": "exact | icontains | gte | lte | isnull", 
      "value": "filter_value"
    }}
  ],
  "ordering": ["field_name", "-field_name"],
  "limit": 10
}}
"""

    groq_client = None
    plan_text = None
    last_error = None
    
    for key in keys:
        try:
            groq_client = Groq(api_key=key)
            planner_response = groq_client.chat.completions.create(
                messages=[
                    {"role": "system", "content": planner_system_prompt},
                    {"role": "user", "content": user_query}
                ],
                model="llama-3.3-70b-versatile",
                temperature=0.0,
                response_format={"type": "json_object"}
            )
            plan_text = planner_response.choices[0].message.content
            break  # Successful call!
        except Exception as e:
            last_error = str(e)
            print(f"Groq query plan call failed: {last_error}. Retrying with next key...")
            continue
            
    if plan_text is None:
        return JsonResponse({'error': f'All Groq keys failed to generate query plan. Last error: {last_error}'}, status=500)
        
    try:
        query_plan = json.loads(plan_text)
    except Exception as e:
        return JsonResponse({'error': f'Failed to parse query plan from LLM: {str(e)}. Plan text: {plan_text}'}, status=500)
        
    # 4. Execute safe Django ORM queries
    db_results_list, err = execute_query_plan(query_plan, tenant_id, doctor=doctor)
    if err:
        serialized_data = f"ORM error encountered: {err}"
    else:
        serialized_data = serialize_results(db_results_list, query_plan.get('target_model'))
        
    # 5. Call Groq to generate a final response based on data
    response_system_prompt = f"""You are an AI-powered Clinical Intelligence Assistant. 
You help doctors retrieve clinical insight from their hospital's database records.

Here is the data retrieved from the hospital's database for the doctor's question:
{serialized_data}

Current Date: {datetime.date.today()}
Current Patient Context (if any):
Patient Name: {patient_name}
Patient ID: {patient_id}
Patient PK: {patient_pk}

Instructions:
1. Answer the doctor's question using ONLY the provided database results.
2. If no data was found or the results are empty, state directly that no matching records were found.
3. Maintain a highly professional, clinical, objective, and extremely concise tone.
4. Format your answer professionally:
   - **For a single record**: Summarize it in a single natural, professional clinical sentence (e.g. "Patient test (PAT-1017-1) is a 22-year-old male with O+ blood type (Emergency contact: +91 7789065432).").
   - **For multiple records (lists)**: Always format them in a clean, compact Markdown Table (e.g., using columns like `Patient ID`, `Name`, `Age/Gender`, `Blood Group`, etc.) to make it easy to scan and fast to generate. Do not list fields line-by-line.
5. Do NOT include conversational preambles, introductory filler (such as "Based on the database results...", "Here is the list:", etc.), or concluding summary remarks. Just output the clinical sentence or Markdown table directly.
6. Protect patient privacy. Under no circumstances reference other hospitals or cross-tenant information.
7. If the doctor asks for clinical analysis or advice, prefix it with a note that this is an AI assistant tool, and the doctor should exercise professional judgment.
"""

    ai_reply = None
    last_error = None
    for key in keys:
        try:
            groq_client = Groq(api_key=key)
            response_completion = groq_client.chat.completions.create(
                messages=[
                    {"role": "system", "content": response_system_prompt},
                    {"role": "user", "content": user_query}
                ],
                model="llama-3.3-70b-versatile",
                temperature=0.2
            )
            ai_reply = response_completion.choices[0].message.content
            break  # Successful call!
        except Exception as e:
            last_error = str(e)
            print(f"Groq response generation call failed: {last_error}. Retrying next key...")
            continue
            
    if ai_reply is None:
        return JsonResponse({'error': f'All Groq keys failed to generate final response. Last error: {last_error}'}, status=500)
        
    # Save to Chat History
    ChatHistory.objects.create(
        tenant=request.user.tenant,
        doctor=doctor,
        query=user_query,
        response=ai_reply
    )
    
    log_action(request.user, "AI Assistant Query", f"Doctor asked: {user_query[:50]}")
    
    return JsonResponse({
        'query_plan': query_plan,
        'results': serialized_data,
        'response': ai_reply
    })


@login_required
@csrf_exempt
def clear_chat_history(request):
    """Clear all ChatHistory records for the logged-in doctor"""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST request required'}, status=400)
    
    doctor = get_object_or_404(Doctor, user=request.user)
    ChatHistory.objects.filter(doctor=doctor).delete()
    log_action(request.user, "AI Chat Cleared", "Doctor cleared their chat history")
    return JsonResponse({'success': True})


