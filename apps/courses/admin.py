from django.contrib import admin, messages
from .models import Category, Course, CourseSection, Lesson, CourseEnrollment


class LessonInline(admin.TabularInline):
    model = Lesson
    extra = 1


class CourseSectionInline(admin.TabularInline):
    model = CourseSection
    extra = 1


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ['title', 'instructor', 'category', 'is_published', 'is_active', 'created_at']
    list_filter = ['is_active', 'is_published', 'category']
    search_fields = ['title', 'instructor__full_name', 'instructor__email']
    inlines = [CourseSectionInline]
    actions = ['publish', 'unpublish']

    def get_changeform_initial_data(self, request):
        # A course added here is normally meant to be seen at once.
        return {'instructor': request.user.pk, 'is_published': True,
                **super().get_changeform_initial_data(request)}

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not (obj.is_published and obj.is_active):
            self.message_user(
                request,
                f'Students cannot see "{obj.title}" until both "Is published" and "Is active" are ticked.',
                messages.WARNING,
            )

    @admin.action(description='Publish selected courses (students can see them)')
    def publish(self, request, queryset):
        count = queryset.update(is_published=True, is_active=True)
        self.message_user(request, f'{count} course(s) are now visible to students.')

    @admin.action(description='Hide selected courses from students')
    def unpublish(self, request, queryset):
        count = queryset.update(is_published=False)
        self.message_user(request, f'{count} course(s) are now hidden.')


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'description']
    search_fields = ['name']


@admin.register(CourseSection)
class CourseSectionAdmin(admin.ModelAdmin):
    list_display = ['title', 'course', 'order']
    list_filter = ['course']
    search_fields = ['title', 'course__title']
    autocomplete_fields = ['course']
    inlines = [LessonInline]


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ['title', 'section', 'order']
    list_filter = ['section__course']
    search_fields = ['title', 'section__title', 'section__course__title']
    autocomplete_fields = ['section']


@admin.register(CourseEnrollment)
class CourseEnrollmentAdmin(admin.ModelAdmin):
    list_display = ['student', 'course', 'enrolled_at', 'progress_percentage', 'is_completed']
    list_filter = ['is_completed']
