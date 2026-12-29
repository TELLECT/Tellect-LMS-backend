from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import PermissionDenied
from apps.authentication.permissions import IsInstructorOrAdmin
from .models import Announcement
from .serializers import AnnouncementSerializer
from .services import notify_audience


class AnnouncementsHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            'name': 'Tellect Campus Announcements API',
            'status': 'active',
            'endpoints': {
                'list': 'list/',
                'create': 'create/',
                'detail': '<id>/',
            },
        })


class AnnouncementListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        from rest_framework.pagination import PageNumberPagination
        announcements = visible_announcements(request.user)
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(announcements, request)
        serializer = AnnouncementSerializer(page if page is not None else announcements, many=True)
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response(serializer.data)


def visible_announcements(user):
    """Published, unexpired announcements meant for this user."""
    announcements = Announcement.objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()), is_published=True,
    ).select_related('author').order_by('-created_at')
    if not user.is_authenticated:
        return announcements.filter(target_audience='ALL')
    if user.role == 'STUDENT':
        return announcements.filter(target_audience__in=['ALL', 'STUDENTS'])
    if user.role == 'INSTRUCTOR':
        return announcements.filter(target_audience__in=['ALL', 'INSTRUCTORS'])
    return announcements


class AnnouncementCreateView(APIView):
    permission_classes = [IsInstructorOrAdmin]

    def post(self, request):
        serializer = AnnouncementSerializer(data=request.data)
        if serializer.is_valid():
            announcement = serializer.save(author=request.user)
            if announcement.is_published:
                notify_audience(announcement)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class AnnouncementDetailView(APIView):
    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsInstructorOrAdmin()]

    def _get_object(self, pk):
        try:
            return Announcement.objects.get(pk=pk)
        except Announcement.DoesNotExist:
            return None

    def _check_own(self, user, announcement):
        if user.role != 'ADMIN' and announcement.author_id != user.id:
            raise PermissionDenied('You can only change your own announcements.')

    def get(self, request, pk):
        # Staff also manage drafts and expired announcements.
        if request.user.is_authenticated and request.user.role in ('ADMIN', 'INSTRUCTOR'):
            announcement = self._get_object(pk)
        else:
            announcement = visible_announcements(request.user).filter(pk=pk).first()
        if not announcement:
            return Response({'error': 'Announcement not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(AnnouncementSerializer(announcement).data)

    def put(self, request, pk):
        announcement = self._get_object(pk)
        if not announcement:
            return Response({'error': 'Announcement not found.'}, status=status.HTTP_404_NOT_FOUND)
        self._check_own(request.user, announcement)
        serializer = AnnouncementSerializer(announcement, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        announcement = self._get_object(pk)
        if not announcement:
            return Response({'error': 'Announcement not found.'}, status=status.HTTP_404_NOT_FOUND)
        self._check_own(request.user, announcement)
        announcement.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
