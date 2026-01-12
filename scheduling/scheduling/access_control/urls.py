from django.urls import path
from . import views

urlpatterns = [
    # Authentication URLs
    path('login/', views.user_login, name='login'),
    path('register/', views.user_register, name='register'),
    path('logout/', views.user_logout, name='logout'),
    
    # Dashboard
    path('', views.dashboard, name='dashboard'),
    
    # ESP32 Device URLs
    path('esp32/', views.esp32_list, name='esp32_list'),
    path('esp32/add/', views.esp32_create, name='esp32_create'),
    path('esp32/<int:pk>/edit/', views.esp32_edit, name='esp32_edit'),
    path('esp32/<int:pk>/delete/', views.esp32_delete, name='esp32_delete'),

    # ESP32 Setup Page (proxies configuration requests to ESP32 AP web server)
    path('esp32/setup/', views.esp32_setup, name='esp32_setup'),
    
    # Faculty URLs
    path('faculty/', views.faculty_list, name='faculty_list'),
    path('faculty/<int:pk>/', views.faculty_detail, name='faculty_detail'),
    path('faculty/add/', views.faculty_create, name='faculty_create'),
    path('faculty/<int:pk>/edit/', views.faculty_edit, name='faculty_edit'),
    path('faculty/<int:pk>/delete/', views.faculty_delete, name='faculty_delete'),
    
    # RFID Card URLs
    path('faculty/<int:faculty_pk>/rfid/register/', views.rfid_register, name='rfid_register'),
    
    # Room URLs
    path('rooms/', views.room_list, name='room_list'),
    path('rooms/add/', views.room_create, name='room_create'),
    path('rooms/<int:pk>/edit/', views.room_edit, name='room_edit'),
    
    # Schedule URLs
    path('schedules/', views.schedule_list, name='schedule_list'),
    path('schedules/add/', views.schedule_create, name='schedule_create'),
    path('schedules/<int:pk>/edit/', views.schedule_edit, name='schedule_edit'),
    path('schedules/<int:pk>/delete/', views.schedule_delete, name='schedule_delete'),
    
    # Access Logs URLs (FIXED - removed duplicate)
    path('logs/', views.access_logs, name='access_logs'),
    path('logs/<int:pk>/delete/', views.delete_access_log, name='delete_access_log'),
    path('logs/bulk-delete/', views.bulk_delete_logs, name='bulk_delete_logs'),
    path('logs/export/', views.export_access_logs, name='export_access_logs'),
    
    # API Endpoints for ESP32 (these MUST come BEFORE other paths to avoid conflicts)
    path('api/check-access/', views.check_access, name='api_check_access'),
    path('api/report-scanned-uid/', views.report_scanned_uid, name='api_report_scanned_uid'),
    path('api/check-registration-mode/', views.check_registration_mode, name='api_check_registration_mode'),

    # API Endpoints for ESP32 Setup Page
    path('api/scan-networks/', views.api_scan_networks, name='api_scan_networks'),
    path('api/save-wifi/', views.api_save_wifi, name='api_save_wifi'),
    path('api/save-server/', views.api_save_server, name='api_save_server'),
    
    # API Endpoints for Web Interface
    path('api/enable-registration/', views.enable_registration_mode, name='api_enable_registration'),
    path('api/disable-registration/', views.disable_registration_mode, name='api_disable_registration'),
    path('api/get-scanned-uid/', views.get_scanned_uid, name='api_get_scanned_uid'),
]