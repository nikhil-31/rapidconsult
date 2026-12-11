from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from .models import UserDevice


@admin.register(UserDevice)
class UserDeviceAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "type", "device_type", "active", "token_suffix", "date_created", "last_updated")
    list_filter = ("type", "device_type", "active")
    search_fields = ("user__username", "user__email", "user__name")
    list_select_related = ("user",)
    raw_id_fields = ("user",)
    readonly_fields = ("date_created", "last_updated")
    ordering = ("-last_updated",)
    actions = ("activate_devices", "deactivate_devices")

    @admin.display(description=_("Token"))
    def token_suffix(self, obj):
        # Push tokens are credentials; the list only shows a short suffix.
        token = obj.registration_id or ""
        return f"...{token[-6:]}" if len(token) > 12 else "***"

    @admin.action(description=_("Mark selected devices as active"))
    def activate_devices(self, request, queryset):
        queryset.update(active=True)

    @admin.action(description=_("Mark selected devices as inactive"))
    def deactivate_devices(self, request, queryset):
        queryset.update(active=False)
