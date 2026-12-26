from rest_framework import serializers
from .models import Video, VideoWatchProgress


class VideoSerializer(serializers.ModelSerializer):
    course_id = serializers.SerializerMethodField()

    class Meta:
        model = Video
        fields = ['id', 'lesson', 'course_id', 'title', 'description', 'video_file', 'thumbnail',
                  'duration_seconds', 'is_downloadable', 'status', 'rejection_reason',
                  'uploaded_by', 'created_at', 'file_size_mb']
        read_only_fields = ['status', 'rejection_reason', 'uploaded_by', 'created_at']

    def get_course_id(self, obj):
        if obj.lesson_id and obj.lesson.section_id:
            return obj.lesson.section.course_id
        return None


class VideoUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Video
        fields = ['lesson', 'title', 'description', 'video_file', 'thumbnail', 'is_downloadable']

    def validate_video_file(self, value):
        allowed_extensions = ['.mp4', '.avi', '.mov', '.mkv', '.webm']
        name = value.name.lower()
        if not any(name.endswith(ext) for ext in allowed_extensions):
            raise serializers.ValidationError('Invalid video file type. Allowed: mp4/avi/mov/mkv/webm.')
        size_mb = value.size / (1024 * 1024)
        if size_mb > 500:
            raise serializers.ValidationError('File size exceeds 500MB limit.')
        valid_mime = ('video/mp4', 'video/x-msvideo', 'video/quicktime', 'video/x-matroska', 'video/webm')
        content_type = getattr(value, 'content_type', '')
        if content_type and content_type not in valid_mime:
            raise serializers.ValidationError(f'Invalid video MIME type: {content_type}.')
        return value

    def validate_thumbnail(self, value):
        if value and value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError('Thumbnail must be under 5MB.')
        return value


class VideoWatchProgressSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoWatchProgress
        fields = ['id', 'video', 'watched_seconds', 'last_watched', 'is_completed']
        read_only_fields = ['video', 'last_watched']
