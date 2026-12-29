from django.contrib import admin
from .models import Video, VideoWatchProgress

@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = ['title', 'lesson', 'status', 'uploaded_by', 'created_at']
    list_filter = ['status']
    search_fields = ['title']
    autocomplete_fields = ['lesson']

    def get_changeform_initial_data(self, request):
        # Staff add videos here themselves, so there is nobody left to approve them.
        return {'uploaded_by': request.user.pk, 'status': 'approved', **super().get_changeform_initial_data(request)}


@admin.register(VideoWatchProgress)
class VideoWatchProgressAdmin(admin.ModelAdmin):
    list_display = ['student', 'video', 'watched_seconds', 'is_completed']
