from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import BranchCode, Student, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['username', 'first_name', 'last_name', 'role', 'is_active', 'last_login']
    list_filter = ['role', 'is_active', 'is_staff']
    fieldsets = BaseUserAdmin.fieldsets + (
        ('SLMS', {'fields': ('role', 'must_change_password')}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ('SLMS', {'fields': ('role',)}),
    )


@admin.register(BranchCode)
class BranchCodeAdmin(admin.ModelAdmin):
    list_display = ['code', 'branch', 'short_name', 'programme_years', 'notes']
    search_fields = ['code', 'branch']


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ['roll_no', 'name', 'branch', 'admission_year', 'year', 'semester', 'is_blocked']
    list_filter = ['branch', 'admission_year', 'is_blocked']
    search_fields = ['roll_no', 'name', 'email']
    readonly_fields = ['admission_year', 'programme_code', 'year', 'semester']
    raw_id_fields = ['user']
