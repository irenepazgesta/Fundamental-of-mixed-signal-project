from django.db import models
from django.core.validators import RegexValidator
from django.utils import timezone
from datetime import datetime, time

class WiFiCredential(models.Model):
    """WiFi credentials for ESP32 devices"""
    PRIORITY_CHOICES = [
        (1, 'Primary'),
        (2, 'Secondary'),
        (3, 'Tertiary'),
    ]
    
    ssid = models.CharField(max_length=32, verbose_name="WiFi SSID")
    password = models.CharField(max_length=64, verbose_name="WiFi Password")
    priority = models.IntegerField(choices=PRIORITY_CHOICES, default=1, 
                                   help_text="1=Primary, 2=Secondary, 3=Tertiary")
    is_active = models.BooleanField(default=True)
    is_ap_mode = models.BooleanField(default=False, 
                                      help_text="Is this an Access Point configuration?")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "WiFi Credential"
        verbose_name_plural = "WiFi Credentials"
        ordering = ['priority', '-is_active']
        unique_together = ['ssid', 'priority']
    
    def __str__(self):
        mode = "AP" if self.is_ap_mode else "STA"
        return f"{self.ssid} (Priority {self.priority}) - {mode}"


class ESP32Device(models.Model):
    """ESP32 Device registered in the system"""
    device_id = models.CharField(max_length=50, unique=True, verbose_name="ESP32 Device ID")
    device_name = models.CharField(max_length=100, help_text="e.g., 'Main Building ESP32'")
    room = models.OneToOneField('Room', on_delete=models.SET_NULL, null=True, blank=True, 
                                 related_name='esp32_device',
                                 help_text="Room assigned to this ESP32")
    mac_address = models.CharField(max_length=17, blank=True, help_text="MAC Address of ESP32")
    ip_address = models.GenericIPAddressField(blank=True, null=True, help_text="Last known IP")
    connected_ssid = models.CharField(max_length=32, blank=True, help_text="Currently connected WiFi SSID")
    is_active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True, help_text="Last communication time")
    firmware_version = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "ESP32 Device"
        verbose_name_plural = "ESP32 Devices"
        ordering = ['device_name']

    def __str__(self):
        room_info = f" - {self.room.room_number}" if self.room else " (Unassigned)"
        return f"{self.device_name}{room_info}"
    
    def is_online(self):
        """Check if device was seen in last 5 minutes"""
        if not self.last_seen:
            return False
        return (timezone.now() - self.last_seen).total_seconds() < 300


class Faculty(models.Model):
    """Faculty member information"""
    employee_id = models.CharField(max_length=20, unique=True)
    full_name = models.CharField(max_length=200)
    department = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Faculties"
        ordering = ['full_name']

    def __str__(self):
        return f"{self.full_name} ({self.employee_id})"


class Room(models.Model):
    """Room information"""
    room_number = models.CharField(max_length=20, unique=True)
    room_name = models.CharField(max_length=100)
    building = models.CharField(max_length=50)
    floor = models.IntegerField()
    capacity = models.IntegerField(default=0)
    room_type = models.CharField(max_length=50, choices=[
        ('Classroom', 'Classroom'),
        ('Laboratory', 'Laboratory'),
        ('Office', 'Office'),
        ('Conference', 'Conference Room'),
        ('Library', 'Library'),
        ('Other', 'Other'),
    ])
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['building', 'floor', 'room_number']

    def __str__(self):
        return f"{self.room_number} - {self.room_name}"


class RFIDCard(models.Model):
    """RFID card assigned to faculty"""
    uid = models.CharField(max_length=50, unique=True, verbose_name="Card UID")
    faculty = models.OneToOneField(Faculty, on_delete=models.CASCADE, related_name='rfid_card')
    issue_date = models.DateField()
    expiry_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "RFID Card"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.uid} - {self.faculty.full_name}"
    
    def is_expired(self):
        """Check if the card has expired"""
        if self.expiry_date:
            return timezone.now().date() > self.expiry_date
        return False


class Schedule(models.Model):
    """Faculty schedule for room access"""
    DAY_CHOICES = [
        ('Monday', 'Monday'),
        ('Tuesday', 'Tuesday'),
        ('Wednesday', 'Wednesday'),
        ('Thursday', 'Thursday'),
        ('Friday', 'Friday'),
        ('Saturday', 'Saturday'),
        ('Sunday', 'Sunday'),
    ]
    
    rfid_card = models.ForeignKey(RFIDCard, on_delete=models.CASCADE, related_name='schedules')
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='schedules')
    day_of_week = models.CharField(max_length=10, choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    subject = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['day_of_week', 'start_time']

    def __str__(self):
        return f"{self.rfid_card.faculty.full_name} - {self.room.room_number} ({self.day_of_week})"
    
    def is_valid_now(self):
        """Check if the schedule is valid for the current day and time"""
        now = timezone.localtime(timezone.now())
        current_day = now.strftime('%A')
        current_time = now.time()
        
        return (
            self.day_of_week == current_day and
            self.start_time <= current_time <= self.end_time and
            self.is_active
        )


class AccessLog(models.Model):
    """Log of all access attempts"""
    rfid_card = models.ForeignKey(RFIDCard, on_delete=models.SET_NULL, null=True, blank=True, related_name='access_logs')
    uid = models.CharField(max_length=50, help_text="Card UID scanned")
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name='access_logs')
    esp32_device = models.ForeignKey(ESP32Device, on_delete=models.SET_NULL, null=True, blank=True, 
                                      related_name='access_logs',
                                      help_text="ESP32 device that processed this access")
    timestamp = models.DateTimeField(auto_now_add=True)
    access_granted = models.BooleanField(default=False)
    denial_reason = models.CharField(max_length=200, blank=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['-timestamp']),
            models.Index(fields=['access_granted']),
        ]

    def __str__(self):
        status = "Granted" if self.access_granted else "Denied"
        return f"{self.uid} - {status} at {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}"