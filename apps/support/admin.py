from django.contrib import admin
from .models import SupportTicket, TicketReply
from .services import after_staff_reply


class TicketReplyInline(admin.TabularInline):
    model = TicketReply
    extra = 1
    fields = ('message', 'sender', 'is_staff_reply', 'created_at')
    readonly_fields = ('sender', 'is_staff_reply', 'created_at')


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ('subject', 'user', 'status', 'priority', 'created_at')
    list_filter = ('status', 'priority')
    search_fields = ('subject', 'user__email')
    inlines = [TicketReplyInline]

    def save_formset(self, request, form, formset, change):
        """A reply typed here is a staff reply, from whoever typed it."""
        replies = formset.save(commit=False)
        for removed in formset.deleted_objects:
            removed.delete()
        for reply in replies:
            is_new = reply.pk is None
            if is_new:
                reply.sender = request.user
                reply.is_staff_reply = True
            reply.save()
            if is_new:
                after_staff_reply(reply)
        formset.save_m2m()


@admin.register(TicketReply)
class TicketReplyAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'sender', 'is_staff_reply', 'created_at')
