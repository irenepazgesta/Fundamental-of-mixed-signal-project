from django.contrib import admin
from django.utils.html import format_html
from django.utils import timezone
from .models import Faculty, Room, RFIDCard, AccessLog, Schedule


# ============================================
# FACULTY ADMIN
# ============================================
@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = ['employee_id', 'full_name', 'department', 'email', 'has_rfid', 'is_active', 'created_at']
    list_filter = ['department', 'is_active', 'created_at']
    search_fields = ['employee_id', 'full_name', 'email', 'department']
    list_per_page = 25
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('employee_id', 'full_name', 'department')
        }),
        ('Contact Information', {
            'fields': ('email', 'phone')
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
    )
    
    def has_rfid(self, obj):
        try:
            rfid = obj.rfid_card
            if rfid.is_expired():
                return format_html(
                    '<span style="color: orange;">⚠ Expired</span>'
                )
            return format_html(
                '<span style="color: green;">✓ Yes</span>'
            )
        except:
            return format_html(
                '<span style="color: red;">✗ No</span>'
            )
    has_rfid.short_description = 'RFID Card'
    
    readonly_fields = ['created_at', 'updated_at']


# ============================================
# ROOM ADMIN
# ============================================
@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ['room_number', 'room_name', 'building', 'floor', 'capacity', 'room_type', 'is_active']
    list_filter = ['building', 'floor', 'room_type', 'is_active']
    search_fields = ['room_number', 'room_name', 'building']
    list_per_page = 25
    
    fieldsets = (
        ('Room Information', {
            'fields': ('room_number', 'room_name', 'room_type')
        }),
        ('Location', {
            'fields': ('building', 'floor')
        }),
        ('Details', {
            'fields': ('capacity', 'is_active')
        }),
    )
    
    readonly_fields = ['created_at']


# ============================================
# RFID CARD ADMIN
# ============================================
@admin.register(RFIDCard)
class RFIDCardAdmin(admin.ModelAdmin):
    list_display = ['uid', 'faculty_name', 'faculty_employee_id', 'issue_date', 'expiry_date', 'status', 'is_active']
    list_filter = ['is_active', 'issue_date', 'expiry_date']
    search_fields = ['uid', 'faculty__full_name', 'faculty__employee_id']
    list_per_page = 25
    date_hierarchy = 'issue_date'
    
    fieldsets = (
        ('Card Information', {
            'fields': ('uid', 'faculty')
        }),
        ('Validity Period', {
            'fields': ('issue_date', 'expiry_date')
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
    )
    
    def faculty_name(self, obj):
        return obj.faculty.full_name
    faculty_name.short_description = 'Faculty Name'
    faculty_name.admin_order_field = 'faculty__full_name'
    
    def faculty_employee_id(self, obj):
        return obj.faculty.employee_id
    faculty_employee_id.short_description = 'Employee ID'
    faculty_employee_id.admin_order_field = 'faculty__employee_id'
    
    def status(self, obj):
        if not obj.is_active:
            return format_html(
                '<span style="background-color: #dc3545; color: white; padding: 3px 10px; border-radius: 3px;">Inactive</span>'
            )
        elif obj.is_expired():
            return format_html(
                '<span style="background-color: #ffc107; color: black; padding: 3px 10px; border-radius: 3px;">Expired</span>'
            )
        else:
            return format_html(
                '<span style="background-color: #28a745; color: white; padding: 3px 10px; border-radius: 3px;">Active</span>'
            )
    status.short_description = 'Status'
    
    readonly_fields = ['created_at']


# ============================================
# SCHEDULE ADMIN
# ============================================
@admin.register(Schedule)
class ScheduleAdmin(admin.ModelAdmin):
    list_display = ['faculty_name', 'room_number', 'day_of_week', 'time_range', 'subject', 'is_valid', 'is_active']
    list_filter = ['day_of_week', 'is_active', 'room__building']
    search_fields = ['rfid_card__faculty__full_name', 'room__room_number', 'subject']
    list_per_page = 25
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Schedule Information', {
            'fields': ('rfid_card', 'room', 'subject')
        }),
        ('Time Schedule', {
            'fields': ('day_of_week', 'start_time', 'end_time')
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
    )
    
    def faculty_name(self, obj):
        return obj.rfid_card.faculty.full_name
    faculty_name.short_description = 'Faculty'
    faculty_name.admin_order_field = 'rfid_card__faculty__full_name'
    
    def room_number(self, obj):
        return obj.room.room_number
    room_number.short_description = 'Room'
    room_number.admin_order_field = 'room__room_number'
    
    def time_range(self, obj):
        return f"{obj.start_time.strftime('%H:%M')} - {obj.end_time.strftime('%H:%M')}"
    time_range.short_description = 'Time'
    
    def is_valid(self, obj):
        if obj.is_valid_now():
            return format_html(
                '<span style="color: green;">✓ Active Now</span>'
            )
        return format_html(
            '<span style="color: gray;">—</span>'
        )
    is_valid.short_description = 'Current Status'
    
    readonly_fields = ['created_at']
    
    # Custom ordering in dropdown
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "rfid_card":
            kwargs["queryset"] = RFIDCard.objects.select_related('faculty').filter(is_active=True).order_by('faculty__full_name')
        if db_field.name == "room":
            kwargs["queryset"] = Room.objects.filter(is_active=True).order_by('room_number')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# ============================================
# ACCESS LOG ADMIN
# ============================================
@admin.register(AccessLog)
class AccessLogAdmin(admin.ModelAdmin):
    list_display = ['timestamp', 'uid', 'faculty_name', 'room_number', 'access_status', 'denial_reason']
    list_filter = ['access_granted', 'timestamp', 'room']
    search_fields = ['uid', 'rfid_card__faculty__full_name', 'room__room_number', 'denial_reason']
    list_per_page = 50
    date_hierarchy = 'timestamp'
    
    fieldsets = (
        ('Access Information', {
            'fields': ('uid', 'rfid_card', 'room', 'timestamp')
        }),
        ('Result', {
            'fields': ('access_granted', 'denial_reason')
        }),
    )
    
    def faculty_name(self, obj):
        if obj.rfid_card:
            return obj.rfid_card.faculty.full_name
        return "Unknown"
    faculty_name.short_description = 'Faculty'
    faculty_name.admin_order_field = 'rfid_card__faculty__full_name'
    
    def room_number(self, obj):
        if obj.room:
            return obj.room.room_number
        return "—"
    room_number.short_description = 'Room'
    room_number.admin_order_field = 'room__room_number'
    
    def access_status(self, obj):
        if obj.access_granted:
            return format_html(
                '<span style="background-color: #28a745; color: white; padding: 3px 10px; border-radius: 3px; font-weight: bold;">✓ GRANTED</span>'
            )
        else:
            return format_html(
                '<span style="background-color: #dc3545; color: white; padding: 3px 10px; border-radius: 3px; font-weight: bold;">✗ DENIED</span>'
            )
    access_status.short_description = 'Status'
    
    readonly_fields = ['timestamp']
    
    # Don't allow adding/editing logs through admin (they should only be created by system)
    def has_add_permission(self, request):
        return False
    
    def has_change_permission(self, request, obj=None):
        return False


# ============================================
# ADMIN SITE CUSTOMIZATION
# ============================================
admin.site.site_header = "RFID Access Control System"
admin.site.site_title = "RFID Admin"
admin.site.index_title = "Welcome to RFID Access Control Administration"