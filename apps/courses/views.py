from django.db.models import Q
from rest_framework import status, viewsets, filters
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from django_filters.rest_framework import DjangoFilterBackend
from apps.authentication.permissions import IsInstructorOrAdmin, check_can_manage
from .models import Category, Course, CourseSection, Lesson, CourseEnrollment, LessonProgress
from .serializers import (
    CategorySerializer, CourseSerializer, CourseDetailSerializer,
    CourseSectionSerializer, LessonSerializer, CourseEnrollmentSerializer,
    LessonProgressSerializer
)
from .progress import recalc_enrollment_progress


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.order_by('id')
    serializer_class = CategorySerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            permission_classes = [AllowAny]
        else:
            permission_classes = [IsInstructorOrAdmin]
        return [permission() for permission in permission_classes]


class CourseInUse(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'Students have joined this course, so it cannot be deleted. Unpublish it instead.'


class CoursePartViewSet(viewsets.ModelViewSet):
    """Something inside a course, which only that course's managers may change."""
    parent_field = None

    def _check(self, parent):
        check_can_manage(self.request.user, parent if isinstance(parent, Course) else parent.course)

    def perform_create(self, serializer):
        self._check(serializer.validated_data[self.parent_field])
        serializer.save()

    def perform_update(self, serializer):
        self._check(getattr(serializer.instance, self.parent_field))
        # It may also be moved, so check where it is going.
        if self.parent_field in serializer.validated_data:
            self._check(serializer.validated_data[self.parent_field])
        serializer.save()

    def perform_destroy(self, instance):
        self._check(getattr(instance, self.parent_field))
        instance.delete()


class CourseViewSet(viewsets.ModelViewSet):
    queryset = Course.objects.all()
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['category', 'is_published']
    search_fields = ['title', 'description']
    ordering_fields = ['created_at', 'price']

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return CourseDetailSerializer
        return CourseSerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            permission_classes = [AllowAny]
        elif self.action in ['enroll', 'unenroll']:
            # This method replaces the permissions given on @action.
            permission_classes = [IsAuthenticated]
        else:
            permission_classes = [IsInstructorOrAdmin]
        return [permission() for permission in permission_classes]

    def get_queryset(self):
        queryset = Course.objects.filter(is_active=True).select_related('instructor', 'category').order_by('id')
        user = self.request.user
        if user.is_authenticated and user.role in ('ADMIN', 'INSTRUCTOR'):
            return queryset
        visible = Q(is_published=True)
        if user.is_authenticated and self.action in ('retrieve', 'unenroll'):
            # Students keep a course they are on if it is unpublished later.
            visible |= Q(pk__in=CourseEnrollment.objects.filter(student=user).values('course'))
        return queryset.filter(visible)

    def perform_create(self, serializer):
        serializer.save(instructor=self.request.user)

    def perform_update(self, serializer):
        check_can_manage(self.request.user, serializer.instance)
        serializer.save()

    def perform_destroy(self, course):
        check_can_manage(self.request.user, course)
        # Deleting would take students' progress, certificates and payments too.
        if course.enrollments.exists() or course.certificates.exists() or course.transactions.exists():
            raise CourseInUse()
        course.delete()

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def enroll(self, request, pk=None):
        course = self.get_object()

        if course.price > 0:
            return Response({'error': 'Payment required to enroll in this course.'}, status=status.HTTP_402_PAYMENT_REQUIRED)

        enrollment, created = CourseEnrollment.objects.get_or_create(student=request.user, course=course)
        if not created:
            return Response({'message': 'Already enrolled.'}, status=status.HTTP_200_OK)
        return Response({'message': 'Enrolled successfully.', 'enrollment': CourseEnrollmentSerializer(enrollment).data}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['delete'], permission_classes=[IsAuthenticated])
    def unenroll(self, request, pk=None):
        course = self.get_object()
        deleted, _ = CourseEnrollment.objects.filter(student=request.user, course=course).delete()
        if not deleted:
            return Response({'error': 'Not enrolled.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'message': 'Unenrolled successfully.'}, status=status.HTTP_200_OK)


class CourseSectionViewSet(CoursePartViewSet):
    parent_field = 'course'
    queryset = CourseSection.objects.select_related('course').all()
    serializer_class = CourseSectionSerializer

    def get_permissions(self):
        # Students need to READ curriculum; only staff can WRITE.
        if self.action in ['list', 'retrieve']:
            permission_classes = [IsAuthenticated]
        else:
            permission_classes = [IsInstructorOrAdmin]
        return [permission() for permission in permission_classes]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_authenticated and getattr(user, 'role', None) in ('ADMIN', 'INSTRUCTOR'):
            return qs
        # Students: only sections of published courses (ideally enrolled; keep published for preview).
        return qs.filter(course__is_published=True, course__is_active=True)


class LessonViewSet(CoursePartViewSet):
    parent_field = 'section'
    queryset = Lesson.objects.select_related('section__course').all()
    serializer_class = LessonSerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve', 'complete']:
            permission_classes = [IsAuthenticated]
        else:
            permission_classes = [IsInstructorOrAdmin]
        return [permission() for permission in permission_classes]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_authenticated and getattr(user, 'role', None) in ('ADMIN', 'INSTRUCTOR'):
            return qs
        return qs.filter(section__course__is_published=True, section__course__is_active=True)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def complete(self, request, pk=None):
        lesson = self.get_object()
        course_id = lesson.section.course_id
        try:
            enrollment = CourseEnrollment.objects.get(student=request.user, course_id=course_id)
        except CourseEnrollment.DoesNotExist:
            # Instructors/admins previewing don't need enrollment.
            if getattr(request.user, 'role', None) in ('ADMIN', 'INSTRUCTOR'):
                return Response({'message': 'Preview mode - no enrollment tracked.'})
            return Response({'error': 'Enroll in the course first.'}, status=status.HTTP_403_FORBIDDEN)
        lp, _ = LessonProgress.objects.get_or_create(enrollment=enrollment, lesson=lesson)
        lp.is_completed = True
        lp.save(update_fields=['is_completed'])
        recalc_enrollment_progress(enrollment)
        return Response({
            'message': 'Lesson marked complete.',
            'progress_percentage': enrollment.progress_percentage,
            'is_completed': enrollment.is_completed,
        })


class MyCoursesViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CourseEnrollmentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return CourseEnrollment.objects.filter(student=self.request.user).select_related(
            'course__instructor', 'course__category').order_by('id')
