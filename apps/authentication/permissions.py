from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied

class IsInstructor(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'INSTRUCTOR')

class IsAdminUserOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated and request.user.role == 'ADMIN')

class IsInstructorOrAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role in ['INSTRUCTOR', 'ADMIN'])


def can_manage_course(user, course):
    """Admins manage every course, instructors only their own."""
    return user.role == 'ADMIN' or (user.role == 'INSTRUCTOR' and course.instructor_id == user.id)


def check_can_manage(user, course):
    if not can_manage_course(user, course):
        raise PermissionDenied('You can only change your own courses.')


class IsAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'ADMIN')
