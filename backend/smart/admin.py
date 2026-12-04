from django.contrib import admin

from .models import ChatMessage, IssueReport


@admin.register(IssueReport)
class IssueReportAdmin(admin.ModelAdmin):
    list_display = ('id', 'created_at', 'category', 'priority', 'status', 'seat', 'summary', 'triaged_by')
    list_filter = ('status', 'priority', 'category')
    search_fields = ('text', 'summary', 'seat__seat_id', 'reporter__username')
    readonly_fields = ('created_at', 'triaged_by', 'reporter')


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'role', 'short')
    list_filter = ('role',)
    search_fields = ('user__username', 'content')
    readonly_fields = ('user', 'role', 'content', 'created_at', 'meta')

    @admin.display(description='Message')
    def short(self, obj):
        return obj.content[:80]
