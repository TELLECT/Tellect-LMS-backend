from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.pagination import PageNumberPagination
from apps.authentication.permissions import IsInstructorOrAdmin, check_can_manage
from apps.courses.progress import is_enrolled, mark_lesson_complete_for_user
from .models import PDFMaterial, PDFReadProgress
from .serializers import PDFMaterialSerializer, PDFReadProgressSerializer


def _pdf_data(pdf, user):
    """Hide the file URL from students when the PDF is not downloadable."""
    data = PDFMaterialSerializer(pdf).data
    if not pdf.is_downloadable and user.role not in ('ADMIN', 'INSTRUCTOR'):
        data.pop('pdf_file', None)
    return data


class PdfsHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            "name": "Tellect Campus PDFs API",
            "endpoints": {
                "course_pdfs": "course/<int:course_id>/",
                "upload": "upload/",
                "my_progress": "my-progress/",
                "pdf_detail": "<int:pk>/",
                "update_progress": "<int:pk>/update-progress/",
            },
        })


class CoursePDFsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, course_id):
        if not is_enrolled(request.user, course_id):
            return Response({'error': 'Enroll in the course to view materials.'}, status=status.HTTP_403_FORBIDDEN)
        pdfs = PDFMaterial.objects.filter(lesson__section__course_id=course_id).select_related('lesson__section').order_by('id')
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(pdfs, request)
        return paginator.get_paginated_response([_pdf_data(pdf, request.user) for pdf in page])


class PDFDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            pdf = PDFMaterial.objects.select_related('lesson__section').get(pk=pk)
        except PDFMaterial.DoesNotExist:
            return Response({'error': 'PDF not found.'}, status=status.HTTP_404_NOT_FOUND)
        if pdf.lesson_id and not is_enrolled(request.user, pdf.lesson.section.course_id):
            return Response({'error': 'Enroll in the course to view this file.'}, status=status.HTTP_403_FORBIDDEN)
        return Response(_pdf_data(pdf, request.user))


class PDFUploadView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request):
        serializer = PDFMaterialSerializer(data=request.data)
        if serializer.is_valid():
            if serializer.validated_data.get('lesson'):
                check_can_manage(request.user, serializer.validated_data['lesson'].section.course)
            serializer.save(uploaded_by=request.user)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UpdatePDFProgressView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        try:
            pdf = PDFMaterial.objects.select_related('lesson__section').get(pk=pk)
        except PDFMaterial.DoesNotExist:
            return Response({'error': 'PDF not found.'}, status=status.HTTP_404_NOT_FOUND)
        if pdf.lesson_id and not is_enrolled(request.user, pdf.lesson.section.course_id):
            return Response({'error': 'Enroll in the course first.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            pages_read = int(request.data.get('pages_read', 0))
            total_pages = int(request.data.get('total_pages', 0))
            time_spent = int(request.data.get('time_spent_minutes', 0))
        except (TypeError, ValueError):
            return Response({'error': 'Progress fields must be integers.'}, status=status.HTTP_400_BAD_REQUEST)
        if pages_read < 0 or total_pages < 0 or time_spent < 0 or pages_read > 10000 or total_pages > 10000:
            return Response({'error': 'Invalid progress values.'}, status=status.HTTP_400_BAD_REQUEST)
        # Once completed, always completed: reading again starts from page one.
        is_completed = (
            total_pages > 0 and pages_read >= total_pages
        ) or PDFReadProgress.objects.filter(student=request.user, pdf=pdf, is_completed=True).exists()

        progress, _ = PDFReadProgress.objects.update_or_create(
            student=request.user,
            pdf=pdf,
            defaults={'pages_read': pages_read, 'total_pages': total_pages, 'time_spent_minutes': time_spent, 'is_completed': is_completed}
        )
        if is_completed and pdf.lesson_id:
            mark_lesson_complete_for_user(request.user, pdf.lesson)
        return Response(PDFReadProgressSerializer(progress).data)


class MyPDFProgressView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        progress = PDFReadProgress.objects.filter(student=request.user).select_related('pdf')
        return Response(PDFReadProgressSerializer(progress, many=True).data)
