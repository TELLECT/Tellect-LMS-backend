from datetime import timedelta
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.pagination import PageNumberPagination
from apps.authentication.permissions import IsInstructorOrAdmin
from apps.courses.progress import is_enrolled
from apps.notifications.utils import create_notification
from .models import CBTExam, Question, CBTAttempt, QuestionAnswer
from .serializers import CBTExamSerializer, QuestionSerializer, CBTAttemptSerializer

MAX_ATTEMPTS_PER_EXAM = 5


def _get_active_attempt_or_timeout(attempt):
    """Enforce duration server-side. Auto time-out expired attempts."""
    if attempt.status != 'in_progress':
        return attempt, False
    duration = attempt.exam.duration_minutes or 60
    deadline = attempt.started_at + timedelta(minutes=duration + 1)  # 1 min grace
    if timezone.now() > deadline:
        _calculate_and_submit(attempt, timed_out=True)
        attempt.refresh_from_db()
        return attempt, True
    return attempt, False


class CbtHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            "name": "Tellect LMS CBT API",
            "endpoints": {
                "course_exams": "course/<int:course_id>/",
                "exam_detail": "<int:exam_id>/",
                "start_exam": "<int:exam_id>/start/",
                "attempt_detail": "attempt/<int:attempt_id>/",
                "save_answer": "attempt/<int:attempt_id>/answer/",
                "submit": "attempt/<int:attempt_id>/submit/",
                "auto_submit": "attempt/<int:attempt_id>/auto-submit/",
                "create_exam": "manage/create/",
                "add_question": "manage/<int:exam_id>/questions/",
            },
        })


class CourseExamsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, course_id):
        if not is_enrolled(request.user, course_id):
            return Response({'error': 'Enroll in the course to view exams.'}, status=status.HTTP_403_FORBIDDEN)
        exams = CBTExam.objects.filter(course_id=course_id, is_active=True)
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(exams, request)
        data = CBTExamSerializer(page if page is not None else exams, many=True).data
        if page is not None:
            return paginator.get_paginated_response(data)
        return Response(data)


class ExamDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, exam_id):
        try:
            exam = CBTExam.objects.select_related('course').get(pk=exam_id, is_active=True)
        except CBTExam.DoesNotExist:
            return Response({'error': 'Exam not found.'}, status=status.HTTP_404_NOT_FOUND)
        if not is_enrolled(request.user, exam.course_id):
            return Response({'error': 'Enroll in the course to view this exam.'}, status=status.HTTP_403_FORBIDDEN)
        data = CBTExamSerializer(exam).data
        # Never expose correct answers or total in detail for students.
        attempts = CBTAttempt.objects.filter(student=request.user, exam=exam).exclude(status='in_progress').count()
        data['attempts_used'] = attempts
        data['attempts_left'] = max(0, MAX_ATTEMPTS_PER_EXAM - attempts)
        return Response(data)


class StartExamView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, exam_id):
        try:
            exam = CBTExam.objects.select_related('course').get(pk=exam_id, is_active=True)
        except CBTExam.DoesNotExist:
            return Response({'error': 'Exam not found.'}, status=status.HTTP_404_NOT_FOUND)
        if not is_enrolled(request.user, exam.course_id):
            return Response({'error': 'Enroll in the course to take this exam.'}, status=status.HTTP_403_FORBIDDEN)

        existing = CBTAttempt.objects.filter(student=request.user, exam=exam, status='in_progress').first()
        if existing:
            existing, timed_out = _get_active_attempt_or_timeout(existing)
            if timed_out:
                return Response({'message': 'Previous attempt timed out.', 'attempt': CBTAttemptSerializer(existing).data})
            questions = Question.objects.filter(exam=exam).order_by('order')
            data = CBTAttemptSerializer(existing).data
            data['questions'] = QuestionSerializer(questions, many=True).data
            return Response(data)

        used = CBTAttempt.objects.filter(student=request.user, exam=exam).exclude(status='in_progress').count()
        if used >= MAX_ATTEMPTS_PER_EXAM:
            return Response({'error': 'Maximum attempts reached.'}, status=status.HTTP_403_FORBIDDEN)

        attempt = CBTAttempt.objects.create(
            student=request.user,
            exam=exam,
            total_questions=exam.questions.count()
        )
        questions = Question.objects.filter(exam=exam).order_by('order')
        for q in questions:
            QuestionAnswer.objects.create(attempt=attempt, question=q)

        data = CBTAttemptSerializer(attempt).data
        data['questions'] = QuestionSerializer(questions, many=True).data
        return Response(data, status=status.HTTP_201_CREATED)


class AttemptDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, attempt_id):
        try:
            attempt = CBTAttempt.objects.select_related('exam').get(pk=attempt_id, student=request.user)
        except CBTAttempt.DoesNotExist:
            return Response({'error': 'Attempt not found.'}, status=status.HTTP_404_NOT_FOUND)
        attempt, _ = _get_active_attempt_or_timeout(attempt)
        return Response(CBTAttemptSerializer(attempt).data)


class SaveAnswerView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        try:
            attempt = CBTAttempt.objects.select_related('exam').get(pk=attempt_id, student=request.user, status='in_progress')
        except CBTAttempt.DoesNotExist:
            return Response({'error': 'Active attempt not found.'}, status=status.HTTP_404_NOT_FOUND)
        attempt, timed_out = _get_active_attempt_or_timeout(attempt)
        if timed_out:
            return Response({'error': 'Time expired. Attempt auto-submitted.'}, status=status.HTTP_400_BAD_REQUEST)

        question_id = request.data.get('question_id')
        selected_option = request.data.get('selected_option')
        if selected_option not in ('A', 'B', 'C', 'D', None, ''):
            return Response({'error': 'selected_option must be A, B, C, or D.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            time_taken = int(request.data.get('time_taken_seconds', 0))
        except (TypeError, ValueError):
            time_taken = 0
        time_taken = max(0, min(time_taken, 3600))

        try:
            question = Question.objects.get(pk=question_id, exam=attempt.exam)
        except Question.DoesNotExist:
            return Response({'error': 'Question not found.'}, status=status.HTTP_404_NOT_FOUND)

        QuestionAnswer.objects.update_or_create(
            attempt=attempt,
            question=question,
            defaults={'selected_option': selected_option or None, 'is_correct': selected_option == question.correct_option, 'time_taken_seconds': time_taken}
        )
        return Response({'message': 'Answer saved.'})


def _calculate_and_submit(attempt, timed_out=False):
    answers = QuestionAnswer.objects.filter(attempt=attempt)
    correct = answers.filter(is_correct=True).count()
    total = attempt.total_questions or answers.count()
    score = int((correct / total * 100)) if total > 0 else 0
    time_taken = int((timezone.now() - attempt.started_at).total_seconds())

    attempt.correct_answers = correct
    attempt.total_questions = total
    attempt.score = score
    attempt.time_taken_seconds = time_taken
    attempt.submitted_at = timezone.now()
    attempt.status = 'timed_out' if timed_out else 'submitted'
    attempt.save()
    return attempt


class SubmitExamView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        try:
            attempt = CBTAttempt.objects.select_related('exam').get(pk=attempt_id, student=request.user, status='in_progress')
        except CBTAttempt.DoesNotExist:
            return Response({'error': 'Active attempt not found.'}, status=status.HTTP_404_NOT_FOUND)

        attempt = _calculate_and_submit(attempt)
        passed = attempt.score >= attempt.exam.pass_score
        create_notification(
            request.user,
            'Exam submitted' if passed else 'Exam result',
            f'{attempt.exam.title}: {attempt.score}% ({"passed" if passed else "failed"}).',
            notification_type='success' if passed else 'info',
        )
        return Response({
            'message': 'Exam submitted.',
            'score': attempt.score,
            'correct_answers': attempt.correct_answers,
            'total_questions': attempt.total_questions,
            'passed': passed,
            'attempt': CBTAttemptSerializer(attempt).data,
        })


class AutoSubmitExamView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, attempt_id):
        try:
            attempt = CBTAttempt.objects.select_related('exam').get(pk=attempt_id, student=request.user, status='in_progress')
        except CBTAttempt.DoesNotExist:
            return Response({'error': 'Active attempt not found.'}, status=status.HTTP_404_NOT_FOUND)

        attempt = _calculate_and_submit(attempt, timed_out=True)
        return Response({
            'message': 'Exam timed out and submitted.',
            'score': attempt.score,
            'correct_answers': attempt.correct_answers,
            'total_questions': attempt.total_questions,
            'passed': attempt.score >= attempt.exam.pass_score,
            'attempt': CBTAttemptSerializer(attempt).data,
        })


class CreateExamView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request):
        serializer = CBTExamSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class AddQuestionView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request, exam_id):
        try:
            exam = CBTExam.objects.get(pk=exam_id)
        except CBTExam.DoesNotExist:
            return Response({'error': 'Exam not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = QuestionSerializer(data={**request.data, 'exam': exam.id} if 'exam' not in request.data else request.data)
        # QuestionSerializer has no exam field by default; attach manually.
        from .serializers import QuestionSerializer as QS
        data = request.data.copy()
        q = Question(
            exam=exam,
            text=data.get('text', ''),
            option_a=data.get('option_a', ''),
            option_b=data.get('option_b', ''),
            option_c=data.get('option_c', ''),
            option_d=data.get('option_d', ''),
            correct_option=data.get('correct_option', 'A'),
            order=data.get('order', 0),
        )
        if q.correct_option not in ('A', 'B', 'C', 'D'):
            return Response({'error': 'correct_option must be A-D.'}, status=status.HTTP_400_BAD_REQUEST)
        if not q.text or not q.option_a or not q.option_b or not q.option_c or not q.option_d:
            return Response({'error': 'text and all options are required.'}, status=status.HTTP_400_BAD_REQUEST)
        q.save()
        exam.total_questions = exam.questions.count()
        exam.save(update_fields=['total_questions'])
        return Response(QS(q).data, status=status.HTTP_201_CREATED)
