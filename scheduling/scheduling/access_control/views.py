from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.contrib import messages
from django.contrib.auth import login, authenticate, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.http import JsonResponse
import json
import urllib.request
import urllib.error
from datetime import datetime, time
from .models import Faculty, Room, RFIDCard, AccessLog, Schedule, ESP32Device
from django.core.paginator import Paginator
from django.db.models import Q
from .models import WiFiCredential


def _esp32_post_json(url: str, payload: dict, timeout_seconds: int = 10) -> dict:
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            body = resp.read().decode('utf-8', errors='replace')
            try:
                return json.loads(body) if body else {}
            except json.JSONDecodeError:
                return {'raw': body}
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode('utf-8', errors='replace'))
        except Exception:
            return {'success': False, 'message': f'ESP32 HTTP error: {e.code}'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def _esp32_get_json(url: str, timeout_seconds: int = 10) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as resp:
            body = resp.read().decode('utf-8', errors='replace')
            return json.loads(body) if body else {}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def _schedule_days(day_of_week_value: str):
    value = (day_of_week_value or '').strip()
    if not value:
        return []
    return [part.strip() for part in value.split('-') if part.strip()]


# ============================================
# AUTHENTICATION VIEWS
# ============================================

def user_login(request):
    """Login view"""
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            messages.success(request, f'Welcome back, {username}!')
            return redirect('dashboard')
        else:
            messages.error(request, 'Invalid username or password.')
    
    return render(request, 'access_control/login.html')


def user_register(request):
    """Registration view"""
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    if request.method == 'POST':
        username = request.POST.get('username')
        email = request.POST.get('email')
        password1 = request.POST.get('password1')
        password2 = request.POST.get('password2')
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        
        # Validation
        if User.objects.filter(username=username).exists():
            messages.error(request, 'Username already exists.')
        elif User.objects.filter(email=email).exists():
            messages.error(request, 'Email already registered.')
        elif password1 != password2:
            messages.error(request, 'Passwords do not match.')
        elif len(password1) < 8:
            messages.error(request, 'Password must be at least 8 characters.')
        else:
            # Create user
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password1,
                first_name=first_name,
                last_name=last_name
            )
            messages.success(request, 'Account created successfully! Please login.')
            return redirect('login')
    
    return render(request, 'access_control/register.html')


def user_logout(request):
    """Logout view"""
    logout(request)
    messages.success(request, 'You have been logged out successfully.')
    return redirect('login')


# ============================================
# DASHBOARD VIEW
# ============================================

@login_required
def dashboard(request):
    """Dashboard view displaying system statistics and recent activity"""
    
    now = timezone.now()
    local_now = timezone.localtime(now)
    today = local_now.date()
    current_day = local_now.strftime('%A')
    
    total_faculty = Faculty.objects.count()
    total_rooms = Room.objects.count()
    total_esp32 = ESP32Device.objects.count()
    online_esp32 = ESP32Device.objects.filter(is_active=True).count()
    
    today_logs = AccessLog.objects.filter(timestamp__date=today)
    granted_today = today_logs.filter(access_granted=True).count()
    denied_today = today_logs.filter(access_granted=False).count()
    
    recent_logs = AccessLog.objects.select_related(
        'rfid_card__faculty', 'room', 'esp32_device'
    ).order_by('-timestamp')[:10]
    
    today_schedules_qs = Schedule.objects.filter(
        is_active=True
    ).select_related('rfid_card__faculty', 'room').order_by('start_time')
    today_schedules = [
        s for s in today_schedules_qs
        if current_day in _schedule_days(s.day_of_week)
    ]
    
    # Get ESP32 devices with their status
    esp32_devices = ESP32Device.objects.select_related('room').all()
    
    context = {
        'total_faculty': total_faculty,
        'total_rooms': total_rooms,
        'total_esp32': total_esp32,
        'online_esp32': online_esp32,
        'granted_today': granted_today,
        'denied_today': denied_today,
        'recent_logs': recent_logs,
        'active_schedules': today_schedules,
        'current_day': current_day,
        'esp32_devices': esp32_devices,
    }
    
    return render(request, 'access_control/dashboard.html', context)


@login_required
def esp32_setup(request):
    return render(request, 'access_control/esp32_setup.html')


@csrf_exempt
@require_http_methods(["GET"])
def api_scan_networks(request):
    esp32_ip = request.GET.get('esp32_ip', '192.168.4.1').strip()
    url = f"http://{esp32_ip}/scan-wifi"
    data = _esp32_get_json(url, timeout_seconds=20)

    if isinstance(data, dict) and 'networks' in data:
        return JsonResponse({'networks': data.get('networks', [])})
    return JsonResponse({'networks': [], 'error': data.get('message', 'Scan failed')}, status=502)


@csrf_exempt
@require_http_methods(["POST"])
def api_save_wifi(request):
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    ssid = (payload.get('ssid') or '').strip()
    password = payload.get('password') or ''
    esp32_ip = (payload.get('esp32_ip') or '192.168.4.1').strip()

    if not ssid:
        return JsonResponse({'success': False, 'error': 'SSID is required'}, status=400)

    url = f"http://{esp32_ip}/save-wifi"
    result = _esp32_post_json(url, {'ssid': ssid, 'password': password}, timeout_seconds=20)

    if result.get('success') is True:
        return JsonResponse({'success': True})
    return JsonResponse({'success': False, 'error': result.get('message', 'ESP32 rejected WiFi config')}, status=502)


@csrf_exempt
@require_http_methods(["POST"])
def api_save_server(request):
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    server_ip = (payload.get('server_ip') or '').strip()
    server_port = payload.get('server_port', 8000)
    esp32_ip = (payload.get('esp32_ip') or '192.168.4.1').strip()

    if not server_ip:
        return JsonResponse({'success': False, 'error': 'server_ip is required'}, status=400)

    try:
        server_port = int(server_port)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'server_port must be a number'}, status=400)

    url = f"http://{esp32_ip}/save-server"
    result = _esp32_post_json(url, {'server_ip': server_ip, 'server_port': server_port}, timeout_seconds=10)

    if result.get('success') is True:
        return JsonResponse({'success': True})
    return JsonResponse({'success': False, 'error': result.get('message', 'ESP32 rejected server config')}, status=502)


# ============================================
# ESP32 DEVICE VIEWS
# ============================================

@login_required
def esp32_list(request):
    """Display all ESP32 devices"""
    devices = ESP32Device.objects.select_related('room').order_by('-created_at')
    context = {'devices': devices}
    return render(request, 'access_control/esp32_list.html', context)


@login_required
def esp32_create(request):
    """Register new ESP32 device"""
    if request.method == 'POST':
        device_id = request.POST.get('device_id').strip().upper()
        device_name = request.POST.get('device_name')
        room_id = request.POST.get('room') or None
        mac_address = request.POST.get('mac_address', '').strip()
        
        if ESP32Device.objects.filter(device_id=device_id).exists():
            messages.error(request, f'ESP32 with ID {device_id} already exists!')
            return redirect('esp32_create')
        
        ESP32Device.objects.create(
            device_id=device_id,
            device_name=device_name,
            room_id=room_id,
            mac_address=mac_address,
            is_active=True
        )
        messages.success(request, f'ESP32 device {device_id} registered successfully!')
        return redirect('esp32_list')
    
    # Get rooms that don't have an ESP32 assigned
    available_rooms = Room.objects.filter(esp32_device__isnull=True, is_active=True)
    context = {'available_rooms': available_rooms}
    return render(request, 'access_control/esp32_form.html', context)


@login_required
def esp32_edit(request, pk):
    """Edit ESP32 device"""
    device = get_object_or_404(ESP32Device, pk=pk)
    
    if request.method == 'POST':
        device.device_name = request.POST.get('device_name')
        room_id = request.POST.get('room') or None
        device.room_id = room_id
        device.mac_address = request.POST.get('mac_address', '').strip()
        device.is_active = request.POST.get('is_active') == 'on'
        device.save()
        
        messages.success(request, 'ESP32 device updated successfully!')
        return redirect('esp32_list')
    
    # Get available rooms (excluding current assignment)
    available_rooms = Room.objects.filter(is_active=True).exclude(
        esp32_device__isnull=False
    ).exclude(pk=device.room.pk if device.room else None)
    
    if device.room:
        available_rooms = list(available_rooms) + [device.room]
    
    context = {'device': device, 'available_rooms': available_rooms}
    return render(request, 'access_control/esp32_form.html', context)


@login_required
def esp32_delete(request, pk):
    """Delete ESP32 device"""
    device = get_object_or_404(ESP32Device, pk=pk)
    
    if request.method == 'POST':
        device.delete()
        messages.success(request, 'ESP32 device deleted successfully!')
        return redirect('esp32_list')
    
    context = {'device': device}
    return render(request, 'access_control/esp32_confirm_delete.html', context)


# ============================================
# FACULTY VIEWS (keeping existing code)
# ============================================

@login_required
def faculty_list(request):
    """Display all faculty members"""
    faculties = Faculty.objects.all().order_by('-created_at')
    context = {'faculties': faculties}
    return render(request, 'access_control/faculty_list.html', context)


@login_required
def faculty_detail(request, pk):
    """Display faculty member details"""
    faculty = get_object_or_404(Faculty, pk=pk)
    try:
        rfid_card = faculty.rfid_card
    except RFIDCard.DoesNotExist:
        rfid_card = None
    
    schedules = Schedule.objects.filter(rfid_card__faculty=faculty) if rfid_card else []
    recent_logs = AccessLog.objects.filter(rfid_card__faculty=faculty).order_by('-timestamp')[:10] if rfid_card else []
    
    context = {
        'faculty': faculty,
        'rfid_card': rfid_card,
        'schedules': schedules,
        'access_logs': recent_logs,
    }
    return render(request, 'access_control/faculty_detail.html', context)


@login_required
def faculty_create(request):
    """Create new faculty member"""
    if request.method == 'POST':
        employee_id = request.POST.get('employee_id')
        full_name = request.POST.get('full_name')
        department = request.POST.get('department')
        email = request.POST.get('email')
        phone = request.POST.get('phone', '')
        context = {
            'faculty': {
                'employee_id': employee_id,
                'full_name': full_name,
                'department': department,
                'email': email,
                'phone': phone,
            }
        }

        if Faculty.objects.filter(employee_id=employee_id).exists():
            messages.error(request, f'Employee ID {employee_id} already exists.')
            return render(request, 'access_control/faculty_form.html', context)

        if Faculty.objects.filter(email=email).exists():
            messages.error(request, f'Email {email} already exists.')
            return render(request, 'access_control/faculty_form.html', context)
        
        Faculty.objects.create(
            employee_id=employee_id,
            full_name=full_name,
            department=department,
            email=email,
            phone=phone
        )
        messages.success(request, 'Faculty member added successfully!')
        return redirect('faculty_list')
    
    return render(request, 'access_control/faculty_form.html')


@login_required
def faculty_edit(request, pk):
    """Edit existing faculty member"""
    faculty = get_object_or_404(Faculty, pk=pk)
    
    if request.method == 'POST':
        employee_id = request.POST.get('employee_id')
        full_name = request.POST.get('full_name')
        department = request.POST.get('department')
        email = request.POST.get('email')
        phone = request.POST.get('phone', '')

        if Faculty.objects.exclude(pk=faculty.pk).filter(employee_id=employee_id).exists():
            messages.error(request, f'Employee ID {employee_id} already exists.')
            context = {'faculty': faculty}
            faculty.employee_id = employee_id
            faculty.full_name = full_name
            faculty.department = department
            faculty.email = email
            faculty.phone = phone
            return render(request, 'access_control/faculty_form.html', context)

        if Faculty.objects.exclude(pk=faculty.pk).filter(email=email).exists():
            messages.error(request, f'Email {email} already exists.')
            context = {'faculty': faculty}
            faculty.employee_id = employee_id
            faculty.full_name = full_name
            faculty.department = department
            faculty.email = email
            faculty.phone = phone
            return render(request, 'access_control/faculty_form.html', context)

        faculty.employee_id = employee_id
        faculty.full_name = full_name
        faculty.department = department
        faculty.email = email
        faculty.phone = phone
        faculty.save()
        
        messages.success(request, 'Faculty member updated successfully!')
        return redirect('faculty_detail', pk=pk)
    
    context = {'faculty': faculty}
    return render(request, 'access_control/faculty_form.html', context)


@login_required
def faculty_delete(request, pk):
    """Delete faculty member"""
    faculty = get_object_or_404(Faculty, pk=pk)
    
    if request.method == 'POST':
        faculty.delete()
        messages.success(request, 'Faculty member deleted successfully!')
        return redirect('faculty_list')
    
    context = {'faculty': faculty}
    return render(request, 'access_control/faculty_confirm_delete.html', context)


# ============================================
# RFID, ROOM, SCHEDULE, LOGS VIEWS (keeping existing)
# ============================================

@login_required
def rfid_register(request, faculty_pk):
    """Register RFID card for faculty"""
    faculty = get_object_or_404(Faculty, pk=faculty_pk)
    
    if request.method == 'POST':
        uid = request.POST.get('uid').strip().upper()
        issue_date = request.POST.get('issue_date')
        expiry_date = request.POST.get('expiry_date') or None
        
        if RFIDCard.objects.filter(uid=uid).exists():
            messages.error(request, f'RFID card with UID {uid} is already registered!')
            return redirect('rfid_register', faculty_pk=faculty_pk)
        
        try:
            existing_card = faculty.rfid_card
            messages.error(request, f'Faculty already has an RFID card registered: {existing_card.uid}')
            return redirect('faculty_detail', pk=faculty_pk)
        except RFIDCard.DoesNotExist:
            pass
        
        RFIDCard.objects.create(
            uid=uid,
            faculty=faculty,
            issue_date=issue_date,
            expiry_date=expiry_date,
            is_active=True
        )
        messages.success(request, f'RFID card {uid} registered successfully!')
        return redirect('faculty_detail', pk=faculty_pk)
    
    context = {'faculty': faculty}
    return render(request, 'access_control/rfid_register.html', context)


@login_required
def room_list(request):
    """Display all rooms"""
    rooms = Room.objects.all().order_by('building', 'floor', 'room_number')
    context = {'rooms': rooms}
    return render(request, 'access_control/room_list.html', context)


@login_required
def room_create(request):
    """Create new room"""
    if request.method == 'POST':
        room_number = request.POST.get('room_number')
        room_name = request.POST.get('room_name')
        building = request.POST.get('building')
        floor = request.POST.get('floor')
        capacity = request.POST.get('capacity')
        room_type = request.POST.get('room_type')
        
        Room.objects.create(
            room_number=room_number,
            room_name=room_name,
            building=building,
            floor=floor,
            capacity=capacity,
            room_type=room_type
        )
        messages.success(request, 'Room added successfully!')
        return redirect('room_list')
    
    return render(request, 'access_control/room_form.html')


@login_required
def room_edit(request, pk):
    """Edit existing room"""
    room = get_object_or_404(Room, pk=pk)
    
    if request.method == 'POST':
        room.room_number = request.POST.get('room_number')
        room.room_name = request.POST.get('room_name')
        room.building = request.POST.get('building')
        room.floor = request.POST.get('floor')
        room.capacity = request.POST.get('capacity')
        room.room_type = request.POST.get('room_type')
        room.save()
        
        messages.success(request, 'Room updated successfully!')
        return redirect('room_list')
    
    context = {'room': room}
    return render(request, 'access_control/room_form.html', context)


@login_required
def schedule_list(request):
    """Display all schedules"""
    schedules = Schedule.objects.select_related('rfid_card__faculty', 'room').order_by('day_of_week', 'start_time')
    context = {'schedules': schedules}
    return render(request, 'access_control/schedule_list.html', context)


@login_required
def schedule_create(request):
    """Create new schedule"""
    if request.method == 'POST':
        rfid_card_id = request.POST.get('rfid_card')
        room_id = request.POST.get('room')
        day_of_week = request.POST.get('day_of_week')
        start_time = request.POST.get('start_time')
        end_time = request.POST.get('end_time')
        subject = request.POST.get('subject', '')
        
        Schedule.objects.create(
            rfid_card_id=rfid_card_id,
            room_id=room_id,
            day_of_week=day_of_week,
            start_time=start_time,
            end_time=end_time,
            subject=subject,
            is_active=True
        )
        messages.success(request, 'Schedule added successfully!')
        return redirect('schedule_list')
    
    rfid_cards = RFIDCard.objects.select_related('faculty').filter(is_active=True)
    rooms = Room.objects.filter(is_active=True)
    context = {'rfid_cards': rfid_cards, 'rooms': rooms}
    return render(request, 'access_control/schedule_form.html', context)


@login_required
def schedule_edit(request, pk):
    """Edit existing schedule"""
    schedule = get_object_or_404(Schedule, pk=pk)
    
    if request.method == 'POST':
        schedule.rfid_card_id = request.POST.get('rfid_card')
        schedule.room_id = request.POST.get('room')
        schedule.day_of_week = request.POST.get('day_of_week')
        schedule.start_time = request.POST.get('start_time')
        schedule.end_time = request.POST.get('end_time')
        schedule.subject = request.POST.get('subject', '')
        schedule.save()
        
        messages.success(request, 'Schedule updated successfully!')
        return redirect('schedule_list')
    
    rfid_cards = RFIDCard.objects.select_related('faculty').filter(is_active=True)
    rooms = Room.objects.filter(is_active=True)
    context = {'schedule': schedule, 'rfid_cards': rfid_cards, 'rooms': rooms}
    return render(request, 'access_control/schedule_form.html', context)


@login_required
def schedule_delete(request, pk):
    """Delete schedule"""
    schedule = get_object_or_404(Schedule, pk=pk)
    
    if request.method == 'POST':
        schedule.delete()
        messages.success(request, 'Schedule deleted successfully!')
        return redirect('schedule_list')
    
    context = {'schedule': schedule}
    return render(request, 'access_control/schedule_confirm_delete.html', context)


@login_required
def access_logs(request):
    """Display access logs with filtering, search, and pagination"""
    
    # Get all logs with related data
    logs = AccessLog.objects.select_related(
        'rfid_card__faculty', 'room', 'esp32_device'
    ).order_by('-timestamp')
    
    # Get filter parameters
    room_filter = request.GET.get('room', '')
    status_filter = request.GET.get('status', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    search_query = request.GET.get('search', '')
    
    # Apply room filter
    if room_filter:
        logs = logs.filter(room_id=room_filter)
    
    # Apply status filter
    if status_filter == 'granted':
        logs = logs.filter(access_granted=True)
    elif status_filter == 'denied':
        logs = logs.filter(access_granted=False)
    
    # Apply date range filter
    if date_from:
        logs = logs.filter(timestamp__date__gte=date_from)
    if date_to:
        logs = logs.filter(timestamp__date__lte=date_to)
    
    # Apply search filter (search by faculty name, employee ID, or UID)
    if search_query:
        logs = logs.filter(
            Q(rfid_card__faculty__full_name__icontains=search_query) |
            Q(rfid_card__faculty__employee_id__icontains=search_query) |
            Q(uid__icontains=search_query)
        )
    
    # Get statistics
    today = timezone.localtime(timezone.now()).date()
    total_logs = AccessLog.objects.count()
    granted_logs = AccessLog.objects.filter(access_granted=True).count()
    denied_logs = AccessLog.objects.filter(access_granted=False).count()
    today_logs = AccessLog.objects.filter(timestamp__date=today).count()
    
    # Pagination
    paginator = Paginator(logs, 50)  # 50 logs per page
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    # Get all rooms for filter dropdown
    rooms = Room.objects.filter(is_active=True).order_by('room_number')
    
    context = {
        'logs': page_obj,
        'rooms': rooms,
        'total_logs': total_logs,
        'granted_logs': granted_logs,
        'denied_logs': denied_logs,
        'today_logs': today_logs,
        'room_filter': room_filter,
        'status_filter': status_filter,
        'date_from': date_from,
        'date_to': date_to,
        'search_query': search_query,
    }
    
    return render(request, 'access_control/access_logs.html', context)


@login_required
def delete_access_log(request, pk):
    """Delete a single access log"""
    log = get_object_or_404(AccessLog, pk=pk)
    
    if request.method == 'POST':
        log.delete()
        messages.success(request, 'Access log deleted successfully!')
        return redirect('access_logs')
    
    context = {'log': log}
    return render(request, 'access_control/access_log_delete.html', context)


@login_required
def bulk_delete_logs(request):
    """Bulk delete access logs based on filters"""
    
    if request.method != 'POST':
        return redirect('access_logs')

    try:
        print("[bulk_delete_logs] HIT", dict(request.POST))

        # Get filter parameters
        room_filter = request.POST.get('room', '')
        status_filter = request.POST.get('status', '')
        date_from = request.POST.get('date_from', '')
        date_to = request.POST.get('date_to', '')
        search_query = request.POST.get('search', '')

        # Build query
        logs = AccessLog.objects.all()

        if room_filter:
            logs = logs.filter(room_id=room_filter)

        if status_filter == 'granted':
            logs = logs.filter(access_granted=True)
        elif status_filter == 'denied':
            logs = logs.filter(access_granted=False)

        if date_from:
            logs = logs.filter(timestamp__date__gte=date_from)
        if date_to:
            logs = logs.filter(timestamp__date__lte=date_to)

        if search_query:
            logs = logs.filter(
                Q(rfid_card__faculty__full_name__icontains=search_query) |
                Q(rfid_card__faculty__employee_id__icontains=search_query) |
                Q(uid__icontains=search_query)
            )

        # Count and delete
        count = logs.count()
        print(f"[bulk_delete_logs] matched={count}")

        if count == 0:
            messages.info(request, 'No access logs matched your filters.')
        else:
            logs.delete()
            messages.success(request, f'Successfully deleted {count} access log(s)!')

        # Redirect back to access logs with the same filters so the user sees the updated list
        from urllib.parse import urlencode

        query_params = {}
        if room_filter:
            query_params['room'] = room_filter
        if status_filter:
            query_params['status'] = status_filter
        if date_from:
            query_params['date_from'] = date_from
        if date_to:
            query_params['date_to'] = date_to
        if search_query:
            query_params['search'] = search_query

        if not query_params:
            return redirect('access_logs')

        return redirect(f"{redirect('access_logs').url}?{urlencode(query_params)}")
    except Exception as e:
        print(f"[bulk_delete_logs] ERROR: {e}")
        messages.error(request, f'Bulk delete failed: {e}')
        return redirect('access_logs')


@login_required
def export_access_logs(request):
    """Export access logs to CSV"""
    import csv
    from django.http import HttpResponse
    
    # Get filter parameters
    room_filter = request.GET.get('room', '')
    status_filter = request.GET.get('status', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    # Build query
    logs = AccessLog.objects.select_related(
        'rfid_card__faculty', 'room', 'esp32_device'
    ).order_by('-timestamp')
    
    if room_filter:
        logs = logs.filter(room_id=room_filter)
    if status_filter == 'granted':
        logs = logs.filter(access_granted=True)
    elif status_filter == 'denied':
        logs = logs.filter(access_granted=False)
    if date_from:
        logs = logs.filter(timestamp__date__gte=date_from)
    if date_to:
        logs = logs.filter(timestamp__date__lte=date_to)
    
    # Create CSV response
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="access_logs.csv"'
    
    writer = csv.writer(response)
    writer.writerow([
        'Timestamp', 'Faculty Name', 'Employee ID', 'Card UID', 
        'Room', 'Status', 'Reason', 'ESP32 Device'
    ])
    
    for log in logs:
        writer.writerow([
            log.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            log.rfid_card.faculty.full_name if log.rfid_card else 'Unknown',
            log.rfid_card.faculty.employee_id if log.rfid_card else 'N/A',
            log.uid,
            log.room.room_number if log.room else 'N/A',
            'Granted' if log.access_granted else 'Denied',
            log.denial_reason or 'Success',
            log.esp32_device.device_name if log.esp32_device else 'Unknown'
        ])
    
    return response


@login_required
def wifi_list(request):
    """Display all WiFi credentials"""
    credentials = WiFiCredential.objects.all().order_by('priority', '-is_active')
    context = {'credentials': credentials}
    return render(request, 'access_control/wifi_list.html', context)


@login_required
def wifi_create(request):
    """Add new WiFi credential"""
    if request.method == 'POST':
        ssid = request.POST.get('ssid').strip()
        password = request.POST.get('password')
        priority = request.POST.get('priority', 1)
        is_ap_mode = request.POST.get('is_ap_mode') == 'on'
        
        # Check if SSID with same priority already exists
        if WiFiCredential.objects.filter(ssid=ssid, priority=priority).exists():
            messages.error(request, f'WiFi "{ssid}" with priority {priority} already exists!')
            return redirect('wifi_create')
        
        WiFiCredential.objects.create(
            ssid=ssid,
            password=password,
            priority=priority,
            is_ap_mode=is_ap_mode,
            is_active=True
        )
        messages.success(request, f'WiFi credential "{ssid}" added successfully!')
        return redirect('wifi_list')
    
    return render(request, 'access_control/wifi_form.html')


@login_required
def wifi_edit(request, pk):
    """Edit WiFi credential"""
    credential = get_object_or_404(WiFiCredential, pk=pk)
    
    if request.method == 'POST':
        credential.ssid = request.POST.get('ssid').strip()
        credential.password = request.POST.get('password')
        credential.priority = request.POST.get('priority', 1)
        credential.is_ap_mode = request.POST.get('is_ap_mode') == 'on'
        credential.is_active = request.POST.get('is_active') == 'on'
        credential.save()
        
        messages.success(request, 'WiFi credential updated successfully!')
        return redirect('wifi_list')
    
    context = {'credential': credential}
    return render(request, 'access_control/wifi_form.html', context)


@login_required
def wifi_delete(request, pk):
    """Delete WiFi credential"""
    credential = get_object_or_404(WiFiCredential, pk=pk)
    
    if request.method == 'POST':
        ssid = credential.ssid
        credential.delete()
        messages.success(request, f'WiFi credential "{ssid}" deleted successfully!')
        return redirect('wifi_list')
    
    context = {'credential': credential}
    return render(request, 'access_control/wifi_confirm_delete.html', context)


# ============================================
# API ENDPOINT FOR ESP32 - ACCESS CHECK
# ============================================

# Add this at the very top of your check_access function to verify it's being called

@csrf_exempt
@require_http_methods(["POST"])
def check_access(request):
    """
    API endpoint for ESP32 to check if RFID card has access to its assigned room
    POST data: {"uid": "RFID_UID", "device_id": "ESP32_DEVICE_ID"}
    """
    # CRITICAL: Log that this endpoint was hit
    print("\n" + "="*80)
    print("🔔 API ENDPOINT HIT: /api/check-access/")
    print("="*80)
    
    try:
        # Log raw request data
        print(f"Request Method: {request.method}")
        print(f"Request Headers: {dict(request.headers)}")
        print(f"Request Body: {request.body.decode('utf-8')}")
        
        data = json.loads(request.body)
        uid = data.get('uid', '').strip().upper()
        device_id = data.get('device_id', '').strip().upper()
        
        print(f"\n{'='*50}")
        print(f"[DEBUG] Access Check Request")
        print(f"{'='*50}")
        print(f"UID: {uid}")
        print(f"Device ID: {device_id}")
        print(f"Request IP: {request.META.get('REMOTE_ADDR')}")
        
        if not uid or not device_id:
            print("[ERROR] Missing UID or Device ID")
            return JsonResponse({
                'access': False,
                'message': 'Missing UID or Device ID'
            }, status=400)
        
        # Get ESP32 device and update last_seen
        try:
            esp32 = ESP32Device.objects.select_related('room').get(device_id=device_id, is_active=True)
            esp32.last_seen = timezone.now()
            esp32.ip_address = request.META.get('REMOTE_ADDR')
            esp32.save(update_fields=['last_seen', 'ip_address'])
            
            print(f"✓ ESP32 Found: {esp32.device_name}")
            print(f"✓ Assigned Room: {esp32.room.room_number if esp32.room else 'None'}")
            print(f"✓ Last Seen Updated: {esp32.last_seen}")
        except ESP32Device.DoesNotExist:
            print(f"[ERROR] ESP32 device not registered: {device_id}")
            print(f"Available devices in database:")
            for dev in ESP32Device.objects.all():
                print(f"  - {dev.device_id} ({dev.device_name})")
            
            AccessLog.objects.create(
                uid=uid,
                access_granted=False,
                denial_reason=f'ESP32 device {device_id} not registered'
            )
            return JsonResponse({
                'access': False,
                'message': 'ESP32 device not registered'
            })
        
        if not esp32.room:
            print(f"[ERROR] ESP32 has no room assigned")
            AccessLog.objects.create(
                uid=uid,
                esp32_device=esp32,
                access_granted=False,
                denial_reason='ESP32 has no room assigned'
            )
            return JsonResponse({
                'access': False,
                'message': 'ESP32 has no room assigned'
            })
        
        # Check if card exists and is active
        try:
            card = RFIDCard.objects.select_related('faculty').get(uid=uid, is_active=True)
            print(f"✓ Card Found: {card.uid}")
            print(f"✓ Faculty: {card.faculty.full_name}")
            print(f"✓ Employee ID: {card.faculty.employee_id}")
        except RFIDCard.DoesNotExist:
            print(f"[DENIED] Card not registered: {uid}")
            print(f"Available cards in database:")
            for c in RFIDCard.objects.all()[:5]:
                print(f"  - {c.uid} ({c.faculty.full_name})")
            
            AccessLog.objects.create(
                uid=uid,
                room=esp32.room,
                esp32_device=esp32,
                access_granted=False,
                denial_reason='Card not registered or inactive'
            )
            return JsonResponse({
                'access': False,
                'message': 'Card not registered'
            })
        
        # Check if card is expired
        if card.is_expired():
            print(f"[DENIED] Card expired")
            AccessLog.objects.create(
                rfid_card=card,
                uid=uid,
                room=esp32.room,
                esp32_device=esp32,
                access_granted=False,
                denial_reason='Card expired'
            )
            return JsonResponse({
                'access': False,
                'message': 'Card expired',
                'name': card.faculty.full_name
            })
        
        # Get current time in local timezone
        now = timezone.now()
        local_now = timezone.localtime(now)
        current_day = local_now.strftime('%A')
        current_time = local_now.time()
        
        print(f"\n📅 Current Day: {current_day}")
        print(f"⏰ Current Time: {current_time}")
        
        # Check schedules for THIS ESP32's room only
        schedules = card.schedules.filter(
            is_active=True,
            room=esp32.room  # CRITICAL: Only check schedules for this room
        )
        
        matching_schedules = [
            s for s in schedules
            if current_day in _schedule_days(s.day_of_week)
        ]
        
        print(f"\n📋 Schedules found for {esp32.room.room_number}: {len(matching_schedules)}")
        
        if len(matching_schedules) == 0:
            print(f"ℹ️  No schedules for this day/room combination")
            print(f"   Checking all schedules for this faculty:")
            all_schedules = card.schedules.filter(is_active=True)
            for sched in all_schedules:
                print(f"   - {sched.day_of_week}: {sched.room.room_number} ({sched.start_time}-{sched.end_time})")
        
        access_granted = False
        reason = f'No active schedule for {esp32.room.room_number} on {current_day}'
        
        for schedule in matching_schedules:
            print(f"\n🔍 Checking Schedule #{schedule.id}:")
            print(f"   Room: {schedule.room.room_number}")
            print(f"   Day: {schedule.day_of_week}")
            print(f"   Time: {schedule.start_time} - {schedule.end_time}")
            print(f"   Subject: {schedule.subject}")
            print(f"   Active: {schedule.is_active}")
            
            # Time comparison
            time_match = schedule.start_time <= current_time <= schedule.end_time
            print(f"   Time Match: {time_match}")
            print(f"      Start ({schedule.start_time}) <= Current ({current_time}) <= End ({schedule.end_time})")
            
            if time_match:
                access_granted = True
                reason = f'Access granted - {schedule.subject or "Class"} ({schedule.start_time.strftime("%H:%M")}-{schedule.end_time.strftime("%H:%M")})'
                print(f"   ✅ MATCH! Access granted")
                break
            else:
                print(f"   ❌ Time mismatch")
                if current_time < schedule.start_time:
                    diff = (datetime.combine(datetime.today(), schedule.start_time) - 
                           datetime.combine(datetime.today(), current_time)).total_seconds() / 60
                    print(f"      Too early by {diff:.0f} minutes")
                else:
                    diff = (datetime.combine(datetime.today(), current_time) - 
                           datetime.combine(datetime.today(), schedule.end_time)).total_seconds() / 60
                    print(f"      Too late by {diff:.0f} minutes")
        
        # Log the access attempt
        log = AccessLog.objects.create(
            rfid_card=card,
            room=esp32.room,
            esp32_device=esp32,
            uid=uid,
            access_granted=access_granted,
            denial_reason=reason if not access_granted else ''
        )
        
        print(f"\n{'='*50}")
        print(f"📝 Access Log Created: ID #{log.id}")
        print(f"{'='*50}")
        print(f"Result: {'✅ GRANTED' if access_granted else '❌ DENIED'}")
        print(f"Reason: {reason}")
        print(f"{'='*50}\n")
        
        response_data = {
            'access': access_granted,
            'message': reason,
            'name': card.faculty.full_name,
            'employee_id': card.faculty.employee_id,
            'room': esp32.room.room_number,
        }
        
        if access_granted:
            response_data['schedule'] = {
                'day': current_day,
                'current_time': current_time.strftime('%H:%M:%S')
            }
        
        print(f"📤 Sending response: {response_data}\n")
        
        return JsonResponse(response_data)
        
    except json.JSONDecodeError as e:
        print(f"[ERROR] JSON Decode Error: {str(e)}")
        print(f"Raw body: {request.body}")
        return JsonResponse({'access': False, 'message': 'Invalid JSON'}, status=400)
    except Exception as e:
        print(f"[ERROR] Server error: {str(e)}")
        import traceback
        traceback.print_exc()
        return JsonResponse({'access': False, 'message': f'Server error: {str(e)}'}, status=500)


@csrf_exempt
@require_http_methods(["GET"])
def check_registration_mode(request):
    """Check if registration mode is enabled"""
    global _registration_mode_enabled
    
    # Log this endpoint being hit
    print(f"📡 API: /api/check-registration-mode/ called from {request.META.get('REMOTE_ADDR')}")
    
    return JsonResponse({'registration_mode': _registration_mode_enabled})


@csrf_exempt
@require_http_methods(["POST"])
def report_scanned_uid(request):
    """ESP32 reports a scanned UID during registration mode"""
    global _last_scanned_uid
    
    print(f"\n📡 API: /api/report-scanned-uid/ called")
    
    try:
        data = json.loads(request.body)
        uid = data.get('uid', '').strip().upper()
        _last_scanned_uid = uid
        
        print(f"✓ UID received and stored: {uid}")
        
        return JsonResponse({'success': True})
    except Exception as e:
        print(f"[ERROR] Failed to process UID: {str(e)}")
        return JsonResponse({'success': False}, status=400)


# Registration mode endpoints (keeping existing code)
_last_scanned_uid = None
_registration_mode_enabled = False

@csrf_exempt
@require_http_methods(["POST"])
def enable_registration_mode(request):
    global _registration_mode_enabled
    _registration_mode_enabled = True
    return JsonResponse({'success': True, 'message': 'Registration mode enabled'})

@csrf_exempt
@require_http_methods(["POST"])
def disable_registration_mode(request):
    global _registration_mode_enabled
    _registration_mode_enabled = False
    return JsonResponse({'success': True, 'message': 'Registration mode disabled'})

@csrf_exempt
@require_http_methods(["GET"])
def get_scanned_uid(request):
    global _last_scanned_uid
    if _last_scanned_uid:
        uid = _last_scanned_uid
        _last_scanned_uid = None
        return JsonResponse({'uid': uid})
    return JsonResponse({'uid': None})

@csrf_exempt
@require_http_methods(["POST"])
def report_scanned_uid(request):
    global _last_scanned_uid
    try:
        data = json.loads(request.body)
        uid = data.get('uid', '').strip().upper()
        _last_scanned_uid = uid
        return JsonResponse({'success': True})
    except:
        return JsonResponse({'success': False}, status=400)

@csrf_exempt
@require_http_methods(["GET"])
def check_registration_mode(request):
    global _registration_mode_enabled
    return JsonResponse({'registration_mode': _registration_mode_enabled})

@csrf_exempt
@require_http_methods(["GET"])
def get_wifi_credentials(request):
    """
    API endpoint for ESP32 to fetch WiFi credentials
    Returns credentials ordered by priority
    """
    print("\n" + "="*80)
    print("📡 API ENDPOINT HIT: /api/get-wifi-credentials/")
    print("="*80)
    
    try:
        # Get device_id from query parameter
        device_id = request.GET.get('device_id', '').strip().upper()
        
        if device_id:
            print(f"Device ID: {device_id}")
            print(f"Request IP: {request.META.get('REMOTE_ADDR')}")
            
            # Update device last_seen if exists
            try:
                esp32 = ESP32Device.objects.get(device_id=device_id, is_active=True)
                esp32.last_seen = timezone.now()
                esp32.ip_address = request.META.get('REMOTE_ADDR')
                esp32.save(update_fields=['last_seen', 'ip_address'])
                print(f"✓ Updated last_seen for {esp32.device_name}")
            except ESP32Device.DoesNotExist:
                print(f"⚠️ Device {device_id} not found in database")
        
        # Get all active WiFi credentials ordered by priority
        credentials = WiFiCredential.objects.filter(is_active=True).order_by('priority')
        
        wifi_list = []
        for cred in credentials:
            wifi_list.append({
                'ssid': cred.ssid,
                'password': cred.password,
                'priority': cred.priority,
                'is_ap_mode': cred.is_ap_mode
            })
            print(f"  - {cred.ssid} (Priority {cred.priority}, AP: {cred.is_ap_mode})")
        
        print(f"✓ Sending {len(wifi_list)} WiFi credential(s)")
        print("="*80 + "\n")
        
        return JsonResponse({
            'success': True,
            'credentials': wifi_list,
            'count': len(wifi_list)
        })
        
    except Exception as e:
        print(f"[ERROR] Failed to get WiFi credentials: {str(e)}")
        import traceback
        traceback.print_exc()
        return JsonResponse({
            'success': False,
            'message': f'Server error: {str(e)}'
        }, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def report_wifi_connection(request):
    """
    API endpoint for ESP32 to report which WiFi it connected to
    POST data: {"device_id": "ESP32-001", "ssid": "MyWiFi", "ip": "192.168.1.100"}
    """
    try:
        data = json.loads(request.body)
        device_id = data.get('device_id', '').strip().upper()
        ssid = data.get('ssid', '').strip()
        ip = data.get('ip', '')
        
        print(f"\n📶 WiFi Connection Report:")
        print(f"  Device: {device_id}")
        print(f"  SSID: {ssid}")
        print(f"  IP: {ip}\n")
        
        if device_id:
            try:
                esp32 = ESP32Device.objects.get(device_id=device_id, is_active=True)
                esp32.connected_ssid = ssid
                esp32.ip_address = ip
                esp32.last_seen = timezone.now()
                esp32.save(update_fields=['connected_ssid', 'ip_address', 'last_seen'])
                print(f"✓ Updated device {esp32.device_name}")
            except ESP32Device.DoesNotExist:
                print(f"⚠️ Device {device_id} not found")
        
        return JsonResponse({'success': True})
        
    except Exception as e:
        print(f"[ERROR] Failed to process WiFi report: {str(e)}")
        return JsonResponse({'success': False, 'message': str(e)}, status=400)