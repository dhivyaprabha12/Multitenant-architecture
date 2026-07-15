import threading

_thread_locals = threading.local()

def get_current_tenant_id():
    return getattr(_thread_locals, 'tenant_id', None)

def set_current_tenant_id(tenant_id):
    _thread_locals.tenant_id = tenant_id

def clear_current_tenant_id():
    if hasattr(_thread_locals, 'tenant_id'):
        del _thread_locals.tenant_id

class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Determine tenant from authenticated user
        if request.user.is_authenticated and hasattr(request.user, 'tenant') and request.user.tenant:
            set_current_tenant_id(request.user.tenant.id)
        else:
            # Check if there is an active tenant in session (useful for Super Admin view switching)
            session_tenant_id = request.session.get('active_tenant_id')
            if session_tenant_id:
                set_current_tenant_id(session_tenant_id)
            else:
                clear_current_tenant_id()

        response = self.get_response(request)
        clear_current_tenant_id()
        return response
