import logging

from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.authentication.permissions import IsInstructorOrAdmin
from .models import Announcement
from .serializers import AnnouncementSerializer


logger = logging.getLogger(__name__)


class AnnouncementsHomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({
            'name': 'Tellect LMS Announcements API',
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
    ).order_by('-created_at')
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
            if not announcement.is_published:
                return Response(serializer.data, status=status.HTTP_201_CREATED)
            try:
                from apps.authentication.models import User
                from apps.notifications.utils import create_notification
                audience = announcement.target_audience
                qs = User.objects.filter(is_active=True, is_verified=True)
                if audience == 'STUDENTS':
                    qs = qs.filter(role='STUDENT')
                elif audience == 'INSTRUCTORS':
                    qs = qs.filter(role='INSTRUCTOR')
                for u in qs.iterator(chunk_size=500):
                    create_notification(
                        u, f'New announcement: {announcement.title}'[:255],
                        (announcement.content or '')[:200],
                        notification_type='info',
                    )
            except Exception:
                logger.exception('Could not notify everyone about announcement %s', announcement.pk)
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
        serializer = AnnouncementSerializer(announcement, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        announcement = self._get_object(pk)
        if not announcement:
            return Response({'error': 'Announcement not found.'}, status=status.HTTP_404_NOT_FOUND)
        announcement.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
