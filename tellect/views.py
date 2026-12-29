# api/views.py
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status
from django.conf import settings
from django.utils import timezone
import logging
from django.db import connection
from django.core.cache import cache
from apps.authentication.models import User
from apps.authentication.permissions import IsAdmin
from apps.courses.models import Course, CourseEnrollment
from apps.payments.models import Transaction

logger = logging.getLogger(__name__)


class ApiHomeView(APIView):
    """
    Enhanced API home view with documentation, stats, and discovery
    """
    permission_classes = [AllowAny]

    def get(self, request):
        # Get API base URL from request
        api_base = request.build_absolute_uri('/api/')
        
        # Get user info if authenticated
        user_info = None
        if request.user.is_authenticated:
            user_info = {
                "username": request.user.full_name,
                "email": request.user.email,
                "role": getattr(request.user, 'role', 'student'),
                "is_authenticated": True
            }
        
        response_data = {
            "name": "Tellect Campus API",
            "version": "2.0.0",
            "description": "Learning Management System Backend API",
            "documentation": {
                "swagger": f"{api_base}docs/",
                "redoc": f"{api_base}redoc/",
                "postman": "https://documenter.getpostman.com/view/...",
            },
            "status": {
                "environment": settings.ENVIRONMENT,  # dev/staging/prod
                "timestamp": timezone.now().isoformat(),
                "maintenance_mode": getattr(settings, 'MAINTENANCE_MODE', False),
            },
            "authentication": {
                "status": "authenticated" if request.user.is_authenticated else "anonymous",
                "user": user_info,
                "login_url": f"{api_base}auth/login/",
                "register_url": f"{api_base}auth/register/",
                "docs": "Use Bearer token in Authorization header"
            },
            "modules": self.get_modules(api_base),
            "pagination": {
                "default_limit": 20,
                "max_limit": 100
            },
            "rate_limits": {
                "anonymous": settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['anon'],
                "authenticated": settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['user'],
            },
            "links": {
                "self": request.build_absolute_uri(),
                "health_check": request.build_absolute_uri('/health/'),
                "metrics": request.build_absolute_uri('/api/metrics/'),
            }
        }
        
        return Response(response_data, status=status.HTTP_200_OK)
    
    def get_modules(self, api_base):
        """Organize modules by category with descriptions"""
        return {
            "core": {
                "auth": {
                    "url": f"{api_base}auth/",
                    "description": "Authentication & user management",
                    "methods": ["POST", "GET", "PUT"]
                },
                "courses": {
                    "url": f"{api_base}courses/",
                    "description": "Course management and browsing",
                    "methods": ["GET", "POST", "PUT", "DELETE"]
                },
                "dashboard": {
                    "url": f"{api_base}dashboard/",
                    "description": "User dashboard and analytics",
                    "methods": ["GET"]
                }
            },
            "content": {
                "videos": {
                    "url": f"{api_base}videos/",
                    "description": "Video content streaming and management",
                    "methods": ["GET", "POST", "PUT", "DELETE"]
                },
                "pdfs": {
                    "url": f"{api_base}pdfs/",
                    "description": "PDF document management",
                    "methods": ["GET", "POST", "PUT", "DELETE"]
                }
            },
            "assessment": {
                "cbt": {
                    "url": f"{api_base}cbt/",
                    "description": "Computer-Based Testing and quizzes",
                    "methods": ["GET", "POST", "PUT"]
                }
            },
            "social": {
                "groups": {
                    "url": f"{api_base}groups/",
                    "description": "Study groups and discussions",
                    "methods": ["GET", "POST", "PUT", "DELETE"]
                },
                "announcements": {
                    "url": f"{api_base}announcements/",
                    "description": "Platform announcements",
                    "methods": ["GET", "POST"]
                }
            },
            "financial": {
                "payments": {
                    "url": f"{api_base}payments/",
                    "description": "Payment processing and history",
                    "methods": ["POST", "GET"]
                }
            },
            "communication": {
                "notifications": {
                    "url": f"{api_base}notifications/",
                    "description": "Push and email notifications",
                    "methods": ["GET", "POST", "PUT"]
                },
                "support": {
                    "url": f"{api_base}support/",
                    "description": "Customer support tickets",
                    "methods": ["GET", "POST"]
                }
            },
            "analytics": {
                "certificates": {
                    "url": f"{api_base}certificates/",
                    "description": "Certificate generation and verification",
                    "methods": ["GET", "POST"]
                },
                "analytics": {
                    "url": f"{api_base}analytics/",
                    "description": "Learning analytics and reports",
                    "methods": ["GET"]
                }
            }
        }


class RootHomeView(APIView):
    """
    Root endpoint - redirects to API documentation
    """
    permission_classes = [AllowAny]

    def get(self, request):
        api_url = request.build_absolute_uri('/api/')
        
        return Response({
            "name": "Tellect Campus Backend",
            "tagline": "Modern Learning Management System",
            "version": "2.0.0",
            "api": {
                "url": api_url,
                "documentation": f"{api_url}docs/",
                "status": "operational"
            },
            "quick_links": {
                "login": f"{api_url}auth/login/",
                "register": f"{api_url}auth/register/",
                "browse_courses": f"{api_url}courses/",
                "health_check": request.build_absolute_uri('/health/')
            },
            "health": {
                "status": "healthy",
                "timestamp": timezone.now().isoformat()
            },
            "company": {
                "name": "Tellect Inc.",
                "website": "https://tellect.com",
                "support_email": "support@tellect.com"
            }
        }, status=status.HTTP_200_OK)


class HealthCheckView(APIView):
    """
    Whether each part works. It is public, so the reasons go to the log only.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        health_data = {
            "status": "healthy",
            "timestamp": timezone.now().isoformat(),
            "services": {
                "database": self.check_database(),
                "cache": self.check_cache(),
                "storage": self.check_storage(),
            },
        }
        
        # Determine overall status
        if all(service["status"] == "healthy" for service in health_data["services"].values()):
            return Response(health_data, status=status.HTTP_200_OK)
        else:
            health_data["status"] = "degraded"
            return Response(health_data, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    
    def _check(self, name, works):
        try:
            healthy = works()
        except Exception:
            logger.exception('Health check failed: %s', name)
            healthy = False
        return {'status': 'healthy' if healthy else 'unhealthy'}

    def check_database(self):
        def works():
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
            return True
        return self._check('database', works)

    def check_cache(self):
        def works():
            cache.set('health_check', 'ok', 5)
            return cache.get('health_check') == 'ok'
        return self._check('cache', works)

    def check_storage(self):
        def works():
            from django.core.files.storage import default_storage
            default_storage.exists('health_check.txt')
            return True
        return self._check('storage', works)


class APIMetricsView(APIView):
    """
    API metrics derived from live database counts. Admins only.
    """
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response({
            'timestamp': timezone.now().isoformat(),
            'users': {
                'total': User.objects.filter(is_active=True).count(),
                'students': User.objects.filter(role='STUDENT', is_active=True).count(),
                'instructors': User.objects.filter(role='INSTRUCTOR', is_active=True).count(),
                'admins': User.objects.filter(role='ADMIN', is_active=True).count(),
            },
            'courses': {
                'total': Course.objects.filter(is_active=True).count(),
                'published': Course.objects.filter(is_active=True, is_published=True).count(),
            },
            'enrollments': CourseEnrollment.objects.count(),
            'transactions': {
                'successful': Transaction.objects.filter(status='SUCCESS').count(),
                'pending': Transaction.objects.filter(status='PENDING').count(),
            },
        })
