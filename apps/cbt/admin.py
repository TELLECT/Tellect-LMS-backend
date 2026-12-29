from django.contrib import admin
from .models import CBTExam, Question, CBTAttempt, QuestionAnswer


class QuestionInline(admin.StackedInline):
    model = Question
    extra = 1


@admin.register(CBTExam)
class CBTExamAdmin(admin.ModelAdmin):
    list_display = ['title', 'course', 'duration_minutes', 'total_questions', 'pass_score', 'is_active']
    list_filter = ['is_active', 'course']
    search_fields = ['title', 'course__title']
    # Counted from the questions themselves.
    exclude = ['total_questions']
    inlines = [QuestionInline]


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ['exam', 'text', 'correct_option', 'order']


@admin.register(CBTAttempt)
class CBTAttemptAdmin(admin.ModelAdmin):
    list_display = ['student', 'exam', 'status', 'score', 'started_at']


@admin.register(QuestionAnswer)
class QuestionAnswerAdmin(admin.ModelAdmin):
    list_display = ['attempt', 'question', 'selected_option', 'is_correct']
