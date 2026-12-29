from datetime import timedelta
from django.utils import timezone
from rest_framework import serializers
from .models import CBTExam, Question, CBTAttempt, QuestionAnswer


class QuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = ['id', 'text', 'option_a', 'option_b', 'option_c', 'option_d', 'order']


class QuestionCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = ['text', 'option_a', 'option_b', 'option_c', 'option_d', 'correct_option', 'order']


class CBTExamSerializer(serializers.ModelSerializer):
    class Meta:
        model = CBTExam
        fields = ['id', 'course', 'title', 'description', 'duration_minutes', 'total_questions', 'pass_score', 'is_active']

    def to_representation(self, exam):
        # The stored total is only updated by the add-question API, not the admin.
        return {**super().to_representation(exam), 'total_questions': exam.questions.count()}


class QuestionAnswerSerializer(serializers.ModelSerializer):
    """`is_correct` and `correct_option` are null until the attempt is over, so
    they cannot be used to find the answers during a test."""
    question = QuestionSerializer(read_only=True)
    is_correct = serializers.SerializerMethodField()
    correct_option = serializers.SerializerMethodField()

    class Meta:
        model = QuestionAnswer
        fields = ['id', 'question', 'selected_option', 'is_correct', 'correct_option', 'time_taken_seconds']

    def get_is_correct(self, answer) -> bool | None:
        return None if answer.attempt.status == 'in_progress' else answer.is_correct

    def get_correct_option(self, answer) -> str | None:
        return None if answer.attempt.status == 'in_progress' else answer.question.correct_option


class CBTAttemptSerializer(serializers.ModelSerializer):
    answers = serializers.SerializerMethodField()
    seconds_left = serializers.SerializerMethodField()

    class Meta:
        model = CBTAttempt
        fields = ['id', 'exam', 'started_at', 'submitted_at', 'status', 'score', 'total_questions', 'correct_answers', 'time_taken_seconds', 'seconds_left', 'answers']

    def get_answers(self, attempt) -> list:
        answers = attempt.answers.select_related('question', 'attempt').order_by('question__order', 'question_id')
        return QuestionAnswerSerializer(answers, many=True).data

    def get_seconds_left(self, attempt) -> int:
        """Time left by the server's clock, so a wrong phone clock is harmless."""
        if attempt.status != 'in_progress':
            return 0
        ends_at = attempt.started_at + timedelta(minutes=attempt.exam.duration_minutes or 60)
        return max(0, int((ends_at - timezone.now()).total_seconds()))
