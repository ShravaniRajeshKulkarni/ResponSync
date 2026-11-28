"""
RESPONSYNC - Database & Data Models Layer
Supports SQLite out of the box (zero-config) and can be toggled to MySQL.
Compatible with the MCA project specification schemas.
"""
import sqlite3
import os
import json
from datetime import datetime

DB_FILE = os.path.join(os.path.dirname(__file__), 'responsync.db')

def get_db_connection():
    conn = sqlite3.connect(DB_FILE, timeout=10, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Hospitals Master Table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS hospitals (
        hospital_id TEXT PRIMARY KEY,
        hospital_name TEXT NOT NULL,
        area TEXT,
        hospital_type TEXT,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        emergency_available INTEGER DEFAULT 1,
        total_beds INTEGER DEFAULT 50,
        icu_beds INTEGER DEFAULT 10,
        emergency_beds INTEGER DEFAULT 15,
        available_beds INTEGER DEFAULT 25,
        available_icu INTEGER DEFAULT 5,
        specializations TEXT,
        contact_number TEXT,
        rating REAL DEFAULT 4.5,
        last_verified_date TEXT
    )
    ''')

    # 2. Hospital Facilities & Specializations
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS hospital_facilities (
        facility_id INTEGER PRIMARY KEY AUTOINCREMENT,
        hospital_id TEXT NOT NULL,
        facility_name TEXT NOT NULL,
        is_available INTEGER DEFAULT 1,
        FOREIGN KEY (hospital_id) REFERENCES hospitals(hospital_id)
    )
    ''')

    # 3. Hospital Resource Availability (Resource-level details)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS hospital_availability (
        resource_id TEXT PRIMARY KEY,
        hospital_id TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        total_count INTEGER DEFAULT 0,
        available_count INTEGER DEFAULT 0,
        last_updated TEXT,
        FOREIGN KEY (hospital_id) REFERENCES hospitals(hospital_id)
    )
    ''')

    # 4. Doctors
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS doctors (
        doctor_id TEXT PRIMARY KEY,
        hospital_id TEXT NOT NULL,
        doctor_name TEXT NOT NULL,
        specialization TEXT NOT NULL,
        is_on_duty INTEGER DEFAULT 1,
        contact_number TEXT,
        FOREIGN KEY (hospital_id) REFERENCES hospitals(hospital_id)
    )
    ''')

    # 5. Ambulances
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ambulances (
        ambulance_id TEXT PRIMARY KEY,
        vehicle_number TEXT NOT NULL,
        ambulance_type TEXT DEFAULT 'ALS', -- ALS (Advanced), BLS (Basic), PTS (Patient Transport)
        driver_name TEXT NOT NULL,
        driver_phone TEXT,
        driver_license TEXT,
        shift_status TEXT DEFAULT 'ONLINE', -- 'ONLINE' or 'OFFLINE'
        current_latitude REAL NOT NULL,
        current_longitude REAL NOT NULL,
        is_available INTEGER DEFAULT 1, -- 1: Available, 0: Dispatched/Busy, 2: Maintenance/Offline
        base_station TEXT,
        last_updated TEXT
    )
    ''')

    # Safe migration for driver license and shift status
    for col_def in [
        ("driver_license", "TEXT"),
        ("shift_status", "TEXT DEFAULT 'ONLINE'")
    ]:
        try:
            cursor.execute(f"ALTER TABLE ambulances ADD COLUMN {col_def[0]} {col_def[1]}")
        except Exception:
            pass

    # 6. Emergency Records
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS emergency_records (
        emergency_id TEXT PRIMARY KEY,
        reporter_type TEXT DEFAULT 'CITIZEN_SOS', -- 'CITIZEN_SOS' or 'BYSTANDER'
        reporter_name TEXT,
        reporter_phone TEXT,
        emergency_type TEXT NOT NULL, -- 'Cardiac', 'Trauma/Accident', 'Respiratory', 'Stroke', 'General'
        severity TEXT DEFAULT 'HIGH', -- 'CRITICAL', 'HIGH', 'MEDIUM', 'LOW'
        patient_count INTEGER DEFAULT 1,
        patient_notes TEXT,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        address TEXT,
        status TEXT DEFAULT 'PENDING', -- PENDING, ASSIGNED, EN_ROUTE_PATIENT, PATIENT_PICKED, EN_ROUTE_HOSPITAL, ARRIVED_HOSPITAL, COMPLETED, CANCELLED
        created_at TEXT NOT NULL,
        no_response_escalated INTEGER DEFAULT 0,
        escalation_time TEXT
    )
    ''')

    # 7. Bystander Reports
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS bystander_reports (
        bystander_report_id INTEGER PRIMARY KEY AUTOINCREMENT,
        emergency_id TEXT NOT NULL,
        witness_name TEXT,
        witness_phone TEXT,
        witness_notes TEXT,
        photo_url TEXT,
        reported_at TEXT NOT NULL,
        FOREIGN KEY (emergency_id) REFERENCES emergency_records(emergency_id)
    )
    ''')

    # 8. Ambulance Assignments
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ambulance_assignments (
        assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        emergency_id TEXT NOT NULL,
        ambulance_id TEXT NOT NULL,
        assigned_at TEXT NOT NULL,
        accepted_at TEXT,
        arrived_at_scene_at TEXT,
        arrived_at_hospital_at TEXT,
        assignment_status TEXT DEFAULT 'ASSIGNED',
        initial_distance_km REAL,
        estimated_eta_mins REAL,
        FOREIGN KEY (emergency_id) REFERENCES emergency_records(emergency_id),
        FOREIGN KEY (ambulance_id) REFERENCES ambulances(ambulance_id)
    )
    ''')

    # 9. Hospital Assignments / Recommendations
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS hospital_assignments (
        assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        emergency_id TEXT NOT NULL,
        hospital_id TEXT NOT NULL,
        recommended_rank INTEGER DEFAULT 1,
        score REAL,
        distance_km REAL,
        pre_arrival_notified INTEGER DEFAULT 1,
        bay_reserved INTEGER DEFAULT 0,
        bay_number TEXT,
        bay_reserved_at TEXT,
        selected_at TEXT NOT NULL,
        FOREIGN KEY (emergency_id) REFERENCES emergency_records(emergency_id),
        FOREIGN KEY (hospital_id) REFERENCES hospitals(hospital_id)
    )
    ''')

    # Safe column migrations for existing databases
    for col_def in [
        ("bay_reserved", "INTEGER DEFAULT 0"),
        ("bay_number", "TEXT"),
        ("bay_reserved_at", "TEXT")
    ]:
        try:
            cursor.execute(f"ALTER TABLE hospital_assignments ADD COLUMN {col_def[0]} {col_def[1]}")
        except Exception:
            pass

    # 10. Emergency Live Tracking Updates (GPS streams)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS emergency_tracking (
        tracking_id INTEGER PRIMARY KEY AUTOINCREMENT,
        emergency_id TEXT NOT NULL,
        ambulance_id TEXT NOT NULL,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        speed REAL DEFAULT 0.0,
        heading REAL DEFAULT 0.0,
        timestamp TEXT NOT NULL,
        status TEXT NOT NULL,
        is_simulated INTEGER DEFAULT 0,
        FOREIGN KEY (emergency_id) REFERENCES emergency_records(emergency_id),
        FOREIGN KEY (ambulance_id) REFERENCES ambulances(ambulance_id)
    )
    ''')

    # 11. Accident Data (For Hotspot Analysis)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS accident_data (
        accident_id TEXT PRIMARY KEY,
        location_name TEXT,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        severity TEXT,
        casualties INTEGER DEFAULT 1,
        weather_condition TEXT,
        road_condition TEXT,
        timestamp TEXT NOT NULL
    )
    ''')

    # 12. Response History (For Analytics & ML training)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS response_history (
        history_id TEXT PRIMARY KEY,
        emergency_id TEXT,
        emergency_type TEXT,
        hour_of_day INTEGER,
        day_of_week INTEGER,
        distance_km REAL,
        traffic_level TEXT, -- 'LOW', 'MODERATE', 'HEAVY'
        response_time_minutes REAL,
        hospital_transit_time_minutes REAL,
        total_mission_time_minutes REAL,
        outcome TEXT
    )
    ''')

    # 13. Traffic Data (Optional live / historical congestion feed)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS traffic_data (
        traffic_id INTEGER PRIMARY KEY,
        timestamp TEXT,
        area TEXT,
        latitude REAL,
        longitude REAL,
        traffic_level TEXT,
        avg_speed_kmph REAL,
        congestion_index REAL
    )
    ''')

    # 14. User Profiles (Name, Number, Blood Group, Address, Emergency Contact, Relation)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS user_profiles (
        user_id TEXT PRIMARY KEY DEFAULT 'USER_DEFAULT',
        full_name TEXT NOT NULL,
        phone_number TEXT NOT NULL,
        blood_group TEXT DEFAULT 'O+',
        address TEXT,
        emergency_contact_name TEXT NOT NULL,
        emergency_contact_phone TEXT NOT NULL,
        emergency_contact_relation TEXT DEFAULT 'Parent',
        medical_conditions TEXT,
        updated_at TEXT
    )
    ''')

    # Seed default user profile if empty
    cursor.execute("SELECT COUNT(*) FROM user_profiles")
    if cursor.fetchone()[0] == 0:
        cursor.execute('''
        INSERT INTO user_profiles 
        (user_id, full_name, phone_number, blood_group, address, emergency_contact_name, emergency_contact_phone, emergency_contact_relation, medical_conditions, updated_at)
        VALUES ('USER_DEFAULT', 'Rahul Sharma', '+91 98765 43210', 'O+', 'Flat 402, Green Glen Layout, Bellandur, Bengaluru', 'Priya Sharma', '+91 98450 12345', 'Spouse', 'No known allergies', datetime('now'))
        ''')

    # 15. Emergency Contact Alerts Log (SMS alerts triggered during SOS)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS emergency_alerts (
        alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
        emergency_id TEXT NOT NULL,
        recipient_name TEXT NOT NULL,
        recipient_phone TEXT NOT NULL,
        recipient_relation TEXT,
        message_content TEXT NOT NULL,
        delivery_channel TEXT DEFAULT 'SMS',
        delivery_status TEXT DEFAULT 'DELIVERED',
        sent_at TEXT NOT NULL
    )
    ''')

    # 16. Incident Events & Audit Trail (Full Chronological Event History)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS incident_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        incident_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        actor TEXT DEFAULT 'SYSTEM',
        related_entity TEXT,
        previous_status TEXT,
        new_status TEXT,
        description TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        FOREIGN KEY (incident_id) REFERENCES emergency_records(emergency_id)
    )
    ''')

    # Safe migrations for columns across tables
    migrations = [
        ("user_profiles", "latitude", "REAL DEFAULT 12.9716"),
        ("user_profiles", "longitude", "REAL DEFAULT 77.5946"),
        ("emergency_records", "is_sos", "INTEGER DEFAULT 0"),
        ("emergency_records", "source", "TEXT DEFAULT 'APP'"),
        ("emergency_records", "sos_timestamp", "TEXT"),
        ("emergency_records", "completed_at", "TEXT"),
        ("emergency_records", "cancelled_at", "TEXT"),
        ("emergency_records", "cancellation_reason", "TEXT"),
        ("doctors", "status", "TEXT DEFAULT 'AVAILABLE'"),
        ("ambulances", "driver_license", "TEXT"),
        ("ambulances", "shift_status", "TEXT DEFAULT 'ONLINE'")
    ]
    for tbl, col, col_type in migrations:
        try:
            cursor.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_type}")
        except Exception:
            pass

    # Ensure licenses are populated for existing ambulances if null
    cursor.execute('''
    UPDATE ambulances
    SET driver_license = 'KA-01-DL-' || substr(ambulance_id, 4) || '892',
        shift_status = CASE WHEN is_available = 1 THEN 'ONLINE' ELSE 'OFFLINE' END
    WHERE driver_license IS NULL
    ''')

    # Seed robust doctor rosters for top hospitals
    seed_doctors = [
        # HOSP-001 (City Multi-Specialty & Trauma)
        ('DOC-101', 'HOSP-001', 'Dr. Ananya Rao', 'Emergency Medicine', 1, '+91 98450 11201', 'AVAILABLE'),
        ('DOC-102', 'HOSP-001', 'Dr. Rahul Nair', 'Trauma Surgery', 1, '+91 98450 11202', 'AVAILABLE'),
        ('DOC-103', 'HOSP-001', 'Dr. Meera Joshi', 'Cardiology & Critical Care', 1, '+91 98450 11203', 'BUSY'),
        ('DOC-104', 'HOSP-001', 'Dr. Karthik Reddy', 'General Medicine & Resuscitation', 1, '+91 98450 11204', 'AVAILABLE'),
        ('DOC-105', 'HOSP-001', 'Dr. Sneha Hegde', 'Neuro Trauma', 0, '+91 98450 11205', 'OFFLINE'),

        # HOSP-002 (Apex Emergency & Heart Institute)
        ('DOC-201', 'HOSP-002', 'Dr. Vikram Prabhu', 'Cardiology & Stent Interventions', 1, '+91 98450 22301', 'AVAILABLE'),
        ('DOC-202', 'HOSP-002', 'Dr. Aditi Deshmukh', 'Emergency Medicine', 1, '+91 98450 22302', 'AVAILABLE'),
        ('DOC-203', 'HOSP-002', 'Dr. Suresh Babu', 'Cardiothoracic Surgery', 1, '+91 98450 22303', 'BUSY'),
        ('DOC-204', 'HOSP-002', 'Dr. Nandini Murthy', 'Intensive Care Unit (ICU)', 1, '+91 98450 22304', 'AVAILABLE'),

        # HOSP-003 (St. Jude LifeCare Hospital)
        ('DOC-301', 'HOSP-003', 'Dr. Rajeshwari Swamy', 'Internal & Emergency Medicine', 1, '+91 98450 33401', 'AVAILABLE'),
        ('DOC-302', 'HOSP-003', 'Dr. George Mathew', 'Orthopedic Trauma', 1, '+91 98450 33402', 'AVAILABLE'),
        ('DOC-303', 'HOSP-003', 'Dr. Kavita Menon', 'Pediatric Emergency', 1, '+91 98450 33403', 'BUSY'),

        # HOSP-004 (Metro General & Trauma Hospital)
        ('DOC-401', 'HOSP-004', 'Dr. Mohammed Farhan', 'Emergency Trauma Chief', 1, '+91 98450 44501', 'AVAILABLE'),
        ('DOC-402', 'HOSP-004', 'Dr. Pooja Balakrishnan', 'Anesthesiology & Critical Care', 1, '+91 98450 44502', 'AVAILABLE'),
        ('DOC-403', 'HOSP-004', 'Dr. Sandeep Kulkarni', 'General Surgery', 1, '+91 98450 44503', 'AVAILABLE'),
        ('DOC-404', 'HOSP-004', 'Dr. Divya Ramesh', 'Stroke & Neurologist', 0, '+91 98450 44504', 'OFFLINE'),

        # HOSP-005 (Aster Greenview Medical Center)
        ('DOC-501', 'HOSP-005', 'Dr. Harish Chandra', 'Trauma & Disaster Management', 1, '+91 98450 55601', 'AVAILABLE'),
        ('DOC-502', 'HOSP-005', 'Dr. Sunita Varma', 'Emergency Medicine Specialist', 1, '+91 98450 55602', 'AVAILABLE'),
        ('DOC-503', 'HOSP-005', 'Dr. Arvind Sen', 'Cardiology', 1, '+91 98450 55603', 'BUSY'),

        # HOSP-006 (Global Care Emergency Unit)
        ('DOC-601', 'HOSP-006', 'Dr. Deepa Chandran', 'Emergency Medicine', 1, '+91 98450 66701', 'AVAILABLE'),
        ('DOC-602', 'HOSP-006', 'Dr. Manoj Gowda', 'Orthopedics & Fractures', 1, '+91 98450 66702', 'AVAILABLE'),

        # HOSP-007 (Sunrise Urgent Care Hospital)
        ('DOC-701', 'HOSP-007', 'Dr. Preeti Shenoy', 'Emergency & Critical Care', 1, '+91 98450 77801', 'AVAILABLE'),
        ('DOC-702', 'HOSP-007', 'Dr. Chetan Kumar', 'General & Trauma Surgery', 1, '+91 98450 77802', 'AVAILABLE')
    ]

    for d in seed_doctors:
        cursor.execute('''
        INSERT INTO doctors (doctor_id, hospital_id, doctor_name, specialization, is_on_duty, contact_number, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(doctor_id) DO UPDATE SET
            hospital_id=excluded.hospital_id,
            doctor_name=excluded.doctor_name,
            specialization=excluded.specialization,
            is_on_duty=excluded.is_on_duty,
            contact_number=excluded.contact_number,
            status=excluded.status
        ''', d)

    conn.commit()
    conn.close()

def log_incident_event(incident_id, event_type, description, actor='SYSTEM', related_entity=None, previous_status=None, new_status=None, timestamp=None):
    """
    Appends an immutable audit event to the incident_events history log.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    ts = timestamp or datetime.now().isoformat()
    try:
        cursor.execute('''
        INSERT INTO incident_events
        (incident_id, event_type, actor, related_entity, previous_status, new_status, description, timestamp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (incident_id, event_type, actor, related_entity, previous_status, new_status, description, ts))
        conn.commit()
    except Exception as e:
        print(f"[Audit Log Error] Failed to log event for {incident_id}: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    init_db()
    print("Database initialized successfully at:", DB_FILE)
