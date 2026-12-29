from rest_framework import serializers
from apps.authentication.serializers import PublicProfileSerializer
from .models import Category, Course, CourseSection, Lesson, CourseEnrollment, LessonProgress

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = '__all__'

class LessonSerializer(serializers.ModelSerializer):
    """`content` is empty for a paid course the caller is not enrolled in."""
    class Meta:
        model = Lesson
        fields = '__all__'

    def to_representation(self, lesson):
        data = super().to_representation(lesson)
        if not self._can_read(lesson.section.course):
            data['content'] = ''
        return data

    def _can_read(self, course):
        if course.price <= 0:
            return True
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        if request.user.role in ('ADMIN', 'INSTRUCTOR'):
            return True
        # Looked up once per response, not once per lesson.
        if 'enrolled_course_ids' not in self.context:
            self.context['enrolled_course_ids'] = set(
                CourseEnrollment.objects.filter(student=request.user).values_list('course_id', flat=True))
        return course.id in self.context['enrolled_course_ids']

class CourseSectionSerializer(serializers.ModelSerializer):
    lessons = LessonSerializer(many=True, read_only=True)
    
    class Meta:
        model = CourseSection
        fields = '__all__'

class CourseSerializer(serializers.ModelSerializer):
    instructor_details = PublicProfileSerializer(source='instructor', read_only=True)
    category_details = CategorySerializer(source='category', read_only=True)

    class Meta:
        model = Course
        fields = [
            'id', 'title', 'description', 'thumbnail', 'instructor', 'instructor_details',
            'category', 'category_details', 'price', 'is_published', 'created_at', 'is_active'
        ]
        read_only_fields = ['instructor']

class CourseDetailSerializer(CourseSerializer):
    sections = CourseSectionSerializer(many=True, read_only=True)
    enrollment = serializers.SerializerMethodField()

    class Meta(CourseSerializer.Meta):
        fields = CourseSerializer.Meta.fields + ['sections', 'enrollment']

    def get_enrollment(self, course):
        """The caller's own progress, or null when not enrolled or signed out."""
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return None
        enrollment = CourseEnrollment.objects.filter(student=request.user, course=course).first()
        if enrollment is None:
            return None
        return {
            'progress_percentage': enrollment.progress_percentage,
            'is_completed': enrollment.is_completed,
            'completed_lessons': list(
                enrollment.lesson_progress.filter(is_completed=True).order_by('lesson_id').values_list('lesson_id', flat=True)
            ),
        }

class CourseEnrollmentSerializer(serializers.ModelSerializer):
    course = CourseSerializer(read_only=True)

    class Meta:
        model = CourseEnrollment
        fields = ['id', 'student', 'course', 'enrolled_at', 'progress_percentage', 'is_completed']
        read_only_fields = ['student', 'progress_percentage', 'is_completed']

class LessonProgressSerializer(serializers.ModelSerializer):
    class Meta:
        model = LessonProgress
        fields = '__all__'
