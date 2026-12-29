from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.pagination import PageNumberPagination
from apps.authentication.permissions import IsAdmin
from apps.courses.models import CourseEnrollment
from .models import Certificate
from .serializers import CertificateSerializer, CertificateVerifySerializer
from .services import generate_certificate_pdf, notify_certificate


class CertificatesHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            'name': 'Tellect Campus Certificates API',
            'status': 'active',
            'endpoints': {
                'my_certificates': 'my/',
                'generate': 'generate/',
                'detail': '<id>/',
                'verify': 'verify/<code>/',
            },
        })


class MyCertificatesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        certificates = Certificate.objects.filter(student=request.user, is_valid=True).select_related('course')
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(certificates, request)
        serializer = CertificateSerializer(page if page is not None else certificates, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response(serializer.data)


class GenerateCertificateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        course_id = request.data.get('course_id')
        try:
            course_id = int(course_id)
        except (TypeError, ValueError):
            return Response({'error': 'course_id is required and must be a number.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            enrollment = CourseEnrollment.objects.select_related('course').get(
                student=request.user,
                course_id=course_id,
                is_completed=True,
            )
        except CourseEnrollment.DoesNotExist:
            return Response(
                {'error': 'Course not found or not completed.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        certificate, created = Certificate.objects.get_or_create(
            student=request.user,
            course=enrollment.course,
        )
        if certificate.is_valid and not certificate.pdf_file:
            generate_certificate_pdf(certificate)
        if created:
            notify_certificate(certificate)
            return Response(
                {'message': 'Certificate generated.', 'certificate': CertificateSerializer(certificate).data},
                status=status.HTTP_201_CREATED,
            )
        if not certificate.is_valid:
            return Response({'error': 'Certificate has been revoked.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {'message': 'Certificate already exists.', 'certificate': CertificateSerializer(certificate).data},
            status=status.HTTP_200_OK,
        )


class CertificateDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            certificate = Certificate.objects.select_related('course', 'student').get(pk=pk)
        except Certificate.DoesNotExist:
            return Response({'error': 'Certificate not found.'}, status=status.HTTP_404_NOT_FOUND)

        if certificate.student != request.user and request.user.role not in ('ADMIN', 'INSTRUCTOR'):
            return Response({'error': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

        return Response(CertificateSerializer(certificate).data)


class VerifyCertificateView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, code):
        try:
            certificate = Certificate.objects.select_related('course', 'student').get(verification_code=code)
        except Certificate.DoesNotExist:
            return Response({'error': 'Certificate not found.'}, status=status.HTTP_404_NOT_FOUND)
        if not certificate.is_valid:
            return Response({'error': 'Certificate has been revoked.', 'valid': False}, status=status.HTTP_410_GONE)
        data = CertificateVerifySerializer(certificate).data
        data['valid'] = True
        data['certificate_number'] = certificate.certificate_number
        return Response(data)


class RevokeCertificateView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        try:
            certificate = Certificate.objects.get(pk=pk)
        except Certificate.DoesNotExist:
            return Response({'error': 'Certificate not found.'}, status=status.HTTP_404_NOT_FOUND)
        certificate.is_valid = False
        certificate.save(update_fields=['is_valid'])
        return Response({'message': 'Certificate revoked.'})
