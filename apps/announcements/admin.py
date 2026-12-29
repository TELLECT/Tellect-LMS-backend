from django.contrib import admin
from .models import Announcement
from .services import notify_audience


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ('title', 'author', 'target_audience', 'is_published', 'created_at')
    list_filter = ('target_audience', 'is_published')
    search_fields = ('title', 'content')

    def get_changeform_initial_data(self, request):
        return {'author': request.user.pk, **super().get_changeform_initial_data(request)}

    def save_model(self, request, obj, form, change):
        first_published = obj.is_published and (not change or 'is_published' in form.changed_data)
        super().save_model(request, obj, form, change)
        if first_published:
            notify_audience(obj)
