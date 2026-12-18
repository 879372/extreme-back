from django.contrib import admin

from .models import ApiKey, Appointment, Entry, Message


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("description", "kind", "amount", "due_date", "status", "category", "origin")
    list_filter = ("kind", "status", "origin", "category")
    search_fields = ("description",)


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("title", "starts_at", "client", "done", "origin")
    list_filter = ("done", "origin")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("phone", "client", "status", "origin", "created_at")
    list_filter = ("status", "origin")

    def has_add_permission(self, request):
        return False


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ("name", "prefix", "user", "last_used_at")

    def has_add_permission(self, request):
        return False
