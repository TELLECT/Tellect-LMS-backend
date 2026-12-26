from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny, IsAdminUser
from rest_framework.pagination import PageNumberPagination
from apps.authentication.permissions import IsInstructorOrAdmin
from apps.courses.progress import is_enrolled, mark_lesson_complete_for_user
from .models import Video, VideoWatchProgress
from .serializers import VideoSerializer, VideoUploadSerializer, VideoWatchProgressSerializer


class VideosHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            "name": "Tellect LMS Videos API",
            "endpoints": {
                "course_videos": "course/<int:course_id>/",
                "upload": "upload/",
                "recently_watched": "recently-watched/",
                "video_detail": "<int:pk>/",
                "update_progress": "<int:pk>/update-progress/",
                "approve": "<int:pk>/approve/",
                "reject": "<int:pk>/reject/",
            },
        })


def _course_id_of(video):
    if video.lesson_id and video.lesson.section_id:
        return video.lesson.section.course_id
    return None


class CourseVideosView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, course_id):
        if not is_enrolled(request.user, course_id):
            return Response({'error': 'Enroll in the course to view videos.'}, status=status.HTTP_403_FORBIDDEN)
        videos = Video.objects.filter(
            lesson__section__course_id=course_id, status='approved'
        ).select_related('lesson__section')
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(videos, request)
        serializer = VideoSerializer(page if page is not None else videos, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response(serializer.data)


class VideoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            video = Video.objects.select_related('lesson__section').get(pk=pk)
        except Video.DoesNotExist:
            return Response({'error': 'Video not found.'}, status=status.HTTP_404_NOT_FOUND)
        if video.status != 'approved' and request.user.role not in ('ADMIN', 'INSTRUCTOR'):
            return Response({'error': 'Video not available.'}, status=status.HTTP_403_FORBIDDEN)
        course_id = _course_id_of(video)
        if course_id and not is_enrolled(request.user, course_id):
            return Response({'error': 'Enroll in the course to view this video.'}, status=status.HTTP_403_FORBIDDEN)
        return Response(VideoSerializer(video).data)


class VideoUploadView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request):
        serializer = VideoUploadSerializer(data=request.data)
        if serializer.is_valid():
            video_file = request.data.get('video_file')
            size_mb = video_file.size / (1024 * 1024) if video_file else 0
            video = serializer.save(uploaded_by=request.user, status='pending', file_size_mb=round(size_mb, 2))
            return Response(VideoSerializer(video).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UpdateWatchProgressView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        try:
            video = Video.objects.select_related('lesson__section').get(pk=pk)
        except Video.DoesNotExist:
            return Response({'error': 'Video not found.'}, status=status.HTTP_404_NOT_FOUND)

        course_id = _course_id_of(video)
        if course_id and not is_enrolled(request.user, course_id):
            return Response({'error': 'Enroll in the course first.'}, status=status.HTTP_403_FORBIDDEN)

        try:
            watched_seconds = int(request.data.get('watched_seconds', 0))
        except (TypeError, ValueError):
            return Response({'error': 'watched_seconds must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
        if watched_seconds < 0 or watched_seconds > 24 * 3600:
            return Response({'error': 'Invalid watched_seconds.'}, status=status.HTTP_400_BAD_REQUEST)

        # Once completed, always completed: watching again starts from zero.
        is_completed = (
            video.duration_seconds > 0 and watched_seconds >= video.duration_seconds * 0.9
        ) or VideoWatchProgress.objects.filter(student=request.user, video=video, is_completed=True).exists()

        progress, _ = VideoWatchProgress.objects.update_or_create(
            student=request.user,
            video=video,
            defaults={'watched_seconds': watched_seconds, 'is_completed': is_completed}
        )
        if is_completed and video.lesson_id:
            mark_lesson_complete_for_user(request.user, video.lesson)
        return Response(VideoWatchProgressSerializer(progress).data)


class RecentlyWatchedView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        progress = VideoWatchProgress.objects.filter(student=request.user).select_related('video').order_by('-last_watched')[:10]
        serializer = VideoWatchProgressSerializer(progress, many=True)
        return Response(serializer.data)


class ApproveVideoView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request, pk):
        try:
            video = Video.objects.get(pk=pk)
        except Video.DoesNotExist:
            return Response({'error': 'Video not found.'}, status=status.HTTP_404_NOT_FOUND)
        video.status = 'approved'
        video.rejection_reason = ''
        video.save(update_fields=['status', 'rejection_reason'])
        return Response({'message': 'Video approved.'})


class RejectVideoView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request, pk):
        try:
            video = Video.objects.get(pk=pk)
        except Video.DoesNotExist:
            return Response({'error': 'Video not found.'}, status=status.HTTP_404_NOT_FOUND)
        reason = str(request.data.get('reason', ''))[:1000]
        video.status = 'rejected'
        video.rejection_reason = reason
        video.save(update_fields=['status', 'rejection_reason'])
        return Response({'message': 'Video rejected.'})
