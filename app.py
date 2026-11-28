"""
RESPONSYNC - Main Flask Application Server
Smart Emergency Response and Hospital Coordination System
"""
import os
import sys
import uuid
import json
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, Response, stream_with_context
from flask_cors import CORS

# Local imports
from database import init_db, get_db_connection, log_incident_event
from services.data_loader import import_user_dataset
from services.allocator import find_and_rank_ambulances, assign_ambulance_to_emergency
from services.hospital_recommender import recommend_and_rank_hospitals, assign_hospital_to_emergency
from services.tracker import record_live_location, get_latest_tracking, advance_simulation_step
from services.escalation import trigger_no_response_escalation
from services.geo_utils import generate_route_waypoints, reverse_geocode, get_real_road_route
from ml.eta_model import eta_predictor
from ml.hotspot_model import analyze_accident_hotspots

UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), 'static', 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__)
app.config['SECRET_KEY'] = 'responsync-emergency-secret-key-2026'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
CORS(app)

# Ensure database and baseline datasets are ready
init_db()
import_user_dataset()

# ==============================================================================
# FRONTEND TEMPLATE ROUTES
# ==============================================================================

@app.route('/')
def index():
    """Portal Home: Switchboard for Citizen SOS, Bystander, Driver, Hospital, Admin."""
    return render_template('index.html')

@app.route('/app')
@app.route('/sos')
def sos_portal():
    """User App Home: 2 Primary Buttons ('Call Ambulance' and 'SOS') + Profile Link."""
    return render_template('sos.html')

@app.route('/profile')
def user_profile_page():
    """User Profile Page: Name, Number, Blood Group, Address, Emergency Contact."""
    return render_template('profile.html')

@app.route('/bystander')
def bystander_portal():
    """Module 4.2: Bystander Assistance Module."""
    return render_template('bystander.html')

@app.route('/track/<emergency_id>')
def track_portal(emergency_id):
    """Module 4.7: Citizen / Public Ambulance Live Tracking Interface."""
    return render_template('tracking.html', emergency_id=emergency_id)

@app.route('/driver')
def driver_portal():
    """Ambulance Driver Cockpit & Profile: License, Vehicle, Login/Logout Shift Toggle."""
    return render_template('ambulance_driver.html')

@app.route('/hospital')
def hospital_portal():
    """Hospital Pre-Arrival Coordination & Profile: Speciality, Doctors & ER Queue."""
    return render_template('hospital_dashboard.html')

@app.route('/admin')
def admin_analytics_portal():
    """Module 4.11 & 4.12: Command Center, Accident Hotspots & Analytics Dashboard."""
    return render_template('admin_analytics.html')

@app.route('/records')
@app.route('/history')
@app.route('/incidents')
def incident_records_page():
    """Module 4.9: Persistent Incident Records, Search, Filter & Audit Timeline."""
    return render_template('incident_records.html')

# ==============================================================================
# USER PROFILE & EMERGENCY CONTACT APIS
# ==============================================================================

@app.route('/api/user/profile', methods=['GET'])
def api_get_user_profile():
    """Returns the saved user profile and emergency contact details."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_profiles WHERE user_id = 'USER_DEFAULT'")
    row = cursor.fetchone()
    conn.close()
    if row:
        return jsonify({'success': True, 'profile': dict(row)})
    return jsonify({
        'success': True,
        'profile': {
            'user_id': 'USER_DEFAULT',
            'full_name': 'Rahul Sharma',
            'phone_number': '+91 98765 43210',
            'blood_group': 'O+',
            'address': 'Flat 402, Green Glen Layout, Bellandur, Bengaluru',
            'emergency_contact_name': 'Priya Sharma',
            'emergency_contact_phone': '+91 98450 12345',
            'emergency_contact_relation': 'Spouse',
            'medical_conditions': 'No known allergies',
            'latitude': 12.9716,
            'longitude': 77.5946
        }
    })

@app.route('/api/user/profile', methods=['POST'])
def api_save_user_profile():
    """Saves or updates the user profile, coordinates and emergency contact."""
    data = request.get_json() or {}
    full_name = data.get('full_name', 'Citizen Requester').strip()
    phone_number = data.get('phone_number', '+91 98765 43210').strip()
    blood_group = data.get('blood_group', 'O+').strip()
    address = data.get('address', 'Bengaluru Metro').strip()
    emg_name = data.get('emergency_contact_name', 'Emergency Contact').strip()
    emg_phone = data.get('emergency_contact_phone', '+91 98450 00000').strip()
    emg_rel = data.get('emergency_contact_relation', 'Parent').strip()
    medical_cond = data.get('medical_conditions', 'None').strip()
    lat = float(data.get('latitude', 12.9716))
    lng = float(data.get('longitude', 77.5946))
    now_iso = datetime.now().isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    INSERT OR REPLACE INTO user_profiles
    (user_id, full_name, phone_number, blood_group, address, emergency_contact_name, emergency_contact_phone, emergency_contact_relation, medical_conditions, latitude, longitude, updated_at)
    VALUES ('USER_DEFAULT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (full_name, phone_number, blood_group, address, emg_name, emg_phone, emg_rel, medical_cond, lat, lng, now_iso))
    conn.commit()
    conn.close()

    return jsonify({
        'success': True,
        'message': 'Profile updated successfully!',
        'profile': {
            'full_name': full_name,
            'phone_number': phone_number,
            'blood_group': blood_group,
            'address': address,
            'latitude': lat,
            'longitude': lng,
            'emergency_contact_name': emg_name,
            'emergency_contact_phone': emg_phone,
            'emergency_contact_relation': emg_rel
        }
    })

@app.route('/api/user/relocate', methods=['POST'])
def api_user_relocate():
    """
    Section 1: Live Relocate endpoint.
    Updates and persists GPS coordinates in user profile, reverses geocode if address missing.
    """
    data = request.get_json() or {}
    lat = float(data.get('latitude', 12.9716))
    lng = float(data.get('longitude', 77.5946))
    addr = data.get('address')
    if not addr or 'Coordinate' in addr or 'GPS' in addr or 'Pinpoint' in addr:
        addr = reverse_geocode(lat, lng)

    now_iso = datetime.now().isoformat()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    UPDATE user_profiles
    SET latitude = ?, longitude = ?, address = COALESCE(?, address), updated_at = ?
    WHERE user_id = 'USER_DEFAULT'
    ''', (lat, lng, addr, now_iso))
    conn.commit()
    conn.close()

    return jsonify({
        'success': True,
        'latitude': lat,
        'longitude': lng,
        'address': addr,
        'message': 'Location updated and persisted in user profile.'
    })

@app.route('/api/emergency/call_ambulance', methods=['POST'])
def api_call_ambulance():
    """
    Button 1: 'Call the Ambulance'.
    Contacts and allocates the nearest ambulance, connects with hospital,
    and attaches user profile and blood group details.
    """
    data = request.get_json() or {}
    emergency_id = f"INC-AMB-{uuid.uuid4().hex[:6].upper()}"

    # Fetch user profile to prefill details
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_profiles WHERE user_id = 'USER_DEFAULT'")
    u_row = cursor.fetchone()
    conn.close()
    u_profile = dict(u_row) if u_row else {}

    lat = float(data.get('latitude', u_profile.get('latitude', 12.9716)))
    lng = float(data.get('longitude', u_profile.get('longitude', 77.5946)))
    emergency_type = data.get('emergency_type', 'General')
    severity = data.get('severity', 'HIGH')
    
    reporter_name = data.get('reporter_name') or u_profile.get('full_name') or 'Citizen Requester'
    reporter_phone = data.get('reporter_phone') or u_profile.get('phone_number') or '+91 98765 43210'
    blood_group = u_profile.get('blood_group', 'O+')

    raw_addr = data.get('address', '')
    if not raw_addr or raw_addr in ['Current GPS Location', 'GPS Pinpoint Location']:
        address = reverse_geocode(lat, lng)
    else:
        address = raw_addr

    patient_notes = f"Ambulance requested by {reporter_name} (Blood: {blood_group}). Transport & admission required."
    now_iso = datetime.now().isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    INSERT INTO emergency_records
    (emergency_id, reporter_type, reporter_name, reporter_phone, emergency_type, severity, patient_count, patient_notes, latitude, longitude, address, status, is_sos, source, created_at)
    VALUES (?, 'CITIZEN_APP', ?, ?, ?, ?, 1, ?, ?, ?, ?, 'PENDING', 0, 'APP_CALL_AMBULANCE', ?)
    ''', (emergency_id, reporter_name, reporter_phone, emergency_type, severity, patient_notes, lat, lng, address, now_iso))
    conn.commit()
    conn.close()

    # Log initial audit event
    log_incident_event(
        incident_id=emergency_id,
        event_type='EMERGENCY_REQUESTED',
        actor='CITIZEN',
        related_entity=None,
        previous_status=None,
        new_status='PENDING',
        description=f"Citizen {reporter_name} requested ambulance at {address} ({emergency_type}, {severity} severity)."
    )

    # 1. Allocate Ambulance
    ranked_ambulances = find_and_rank_ambulances(lat, lng, emergency_type, severity)
    assigned_ambulance = None
    if ranked_ambulances:
        assigned_ambulance = ranked_ambulances[0]
        ml_eta = eta_predictor.predict_eta(
            distance_km=assigned_ambulance['distance_km'],
            traffic_level='MODERATE',
            emergency_type=emergency_type
        )
        eta_minutes = ml_eta['predicted_eta_minutes']
        assign_ambulance_to_emergency(
            emergency_id=emergency_id,
            ambulance_id=assigned_ambulance['ambulance_id'],
            distance_km=assigned_ambulance['distance_km'],
            eta_mins=eta_minutes
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='AMBULANCE_ASSIGNED',
            actor='SYSTEM',
            related_entity=assigned_ambulance['ambulance_id'],
            previous_status='PENDING',
            new_status='ASSIGNED',
            description=f"Assigned ambulance {assigned_ambulance['vehicle_number']} (Driver: {assigned_ambulance['driver_name']}, ETA: ~{eta_minutes} mins)."
        )

    # 2. Connect with Hospital
    ranked_hospitals = recommend_and_rank_hospitals(lat, lng, emergency_type, severity)
    assigned_hospital = None
    if ranked_hospitals:
        assigned_hospital = ranked_hospitals[0]
        assign_hospital_to_emergency(
            emergency_id=emergency_id,
            hospital_id=assigned_hospital['hospital_id'],
            rank=1,
            score=assigned_hospital['total_score'],
            distance_km=assigned_hospital['distance_km']
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='HOSPITAL_CONNECTED',
            actor='SYSTEM',
            related_entity=assigned_hospital['hospital_id'],
            description=f"Connected with destination hospital {assigned_hospital['hospital_name']} (Beds available: {assigned_hospital.get('available_emergency_beds', 'Ready')})."
        )

    return jsonify({
        'success': True,
        'action': 'CALL_AMBULANCE',
        'emergency_id': emergency_id,
        'assigned_ambulance': assigned_ambulance,
        'recommended_hospital': assigned_hospital,
        'address': address,
        'tracking_url': f"/track/{emergency_id}"
    })

# ==============================================================================
# REST API ENDPOINTS
# ==============================================================================

@app.route('/api/emergency/sos', methods=['POST'])
def api_create_sos():
    """
    Button 2: 'SOS Emergency'.
    Simultaneously:
    1. Sends urgent emergency alert to the user's saved emergency contact (with location & details).
    2. Calls and dispatches the nearest ambulance.
    3. Coordinates with the most suitable hospital.
    """
    data = request.get_json() or {}
    emergency_id = f"INC-SOS-{uuid.uuid4().hex[:6].upper()}"

    # Fetch user profile to get emergency contact and medical details
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_profiles WHERE user_id = 'USER_DEFAULT'")
    u_row = cursor.fetchone()
    u_profile = dict(u_row) if u_row else {
        'full_name': 'Citizen Requester',
        'phone_number': '+91 98765 43210',
        'blood_group': 'O+',
        'emergency_contact_name': 'Emergency Contact',
        'emergency_contact_phone': '+91 98450 12345',
        'emergency_contact_relation': 'Parent'
    }

    lat = float(data.get('latitude', u_profile.get('latitude', 12.9716)))
    lng = float(data.get('longitude', u_profile.get('longitude', 77.5946)))
    emergency_type = data.get('emergency_type', 'General')
    severity = 'CRITICAL' # SOS is critical priority
    
    reporter_name = data.get('reporter_name') or u_profile.get('full_name')
    reporter_phone = data.get('reporter_phone') or u_profile.get('phone_number')
    blood_group = u_profile.get('blood_group', 'O+')

    # Auto-resolve human-readable street/neighborhood address if generic
    raw_addr = data.get('address', '')
    if not raw_addr or raw_addr in ['Current GPS Location', 'GPS Pinpoint Location']:
        address = reverse_geocode(lat, lng)
    else:
        address = raw_addr

    patient_notes = f"CRITICAL SOS TRIGGERED by {reporter_name} (Blood: {blood_group}). Emergency contact alerted."
    now_iso = datetime.now().isoformat()

    cursor.execute('''
    INSERT INTO emergency_records
    (emergency_id, reporter_type, reporter_name, reporter_phone, emergency_type, severity, patient_count, patient_notes, latitude, longitude, address, status, is_sos, source, sos_timestamp, created_at)
    VALUES (?, 'CITIZEN_SOS', ?, ?, ?, ?, 1, ?, ?, ?, ?, 'PENDING', 1, 'SOS', ?, ?)
    ''', (emergency_id, reporter_name, reporter_phone, emergency_type, severity, patient_notes, lat, lng, address, now_iso, now_iso))
    conn.commit()

    # Log SOS activation event
    log_incident_event(
        incident_id=emergency_id,
        event_type='SOS_TRIGGERED',
        actor='CITIZEN',
        previous_status=None,
        new_status='PENDING',
        description=f"CRITICAL SOS TRIGGERED by {reporter_name} (Blood: {blood_group}) at {address}."
    )

    # 1. Allocate Ambulance
    ranked_ambulances = find_and_rank_ambulances(lat, lng, emergency_type, severity)
    assigned_ambulance = None
    if ranked_ambulances:
        assigned_ambulance = ranked_ambulances[0]
        ml_eta = eta_predictor.predict_eta(
            distance_km=assigned_ambulance['distance_km'],
            traffic_level='MODERATE',
            emergency_type=emergency_type
        )
        eta_minutes = ml_eta['predicted_eta_minutes']
        assign_ambulance_to_emergency(
            emergency_id=emergency_id,
            ambulance_id=assigned_ambulance['ambulance_id'],
            distance_km=assigned_ambulance['distance_km'],
            eta_mins=eta_minutes
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='AMBULANCE_ASSIGNED',
            actor='SYSTEM',
            related_entity=assigned_ambulance['ambulance_id'],
            previous_status='PENDING',
            new_status='ASSIGNED',
            description=f"Assigned ambulance {assigned_ambulance['vehicle_number']} (Driver: {assigned_ambulance['driver_name']}, ETA: ~{eta_minutes} mins)."
        )

    # 2. Coordinate with Hospital
    ranked_hospitals = recommend_and_rank_hospitals(lat, lng, emergency_type, severity)
    assigned_hospital = None
    if ranked_hospitals:
        assigned_hospital = ranked_hospitals[0]
        assign_hospital_to_emergency(
            emergency_id=emergency_id,
            hospital_id=assigned_hospital['hospital_id'],
            rank=1,
            score=assigned_hospital['total_score'],
            distance_km=assigned_hospital['distance_km']
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='HOSPITAL_CONNECTED',
            actor='SYSTEM',
            related_entity=assigned_hospital['hospital_id'],
            description=f"Connected with ER hospital {assigned_hospital['hospital_name']} (ER beds: {assigned_hospital.get('available_emergency_beds', 'Ready')})."
        )

    # 3. Trigger Emergency Contact Alert Notification
    emg_contact_name = u_profile.get('emergency_contact_name', 'Emergency Contact')
    emg_contact_phone = u_profile.get('emergency_contact_phone', '+91 98450 12345')
    emg_relation = u_profile.get('emergency_contact_relation', 'Family')
    
    amb_info = f"Ambulance {assigned_ambulance['vehicle_number']} dispatched" if assigned_ambulance else "Ambulance dispatched"
    hosp_info = f"Destination: {assigned_hospital['hospital_name']}" if assigned_hospital else ""

    sms_text = (
        f"EMERGENCY ALERT: {reporter_name} (Blood: {blood_group}) has triggered SOS distress at {address}. "
        f"{amb_info}. {hosp_info}. Live Tracking: http://localhost:5000/track/{emergency_id}"
    )

    cursor.execute('''
    INSERT INTO emergency_alerts
    (emergency_id, recipient_name, recipient_phone, recipient_relation, message_content, delivery_channel, delivery_status, sent_at)
    VALUES (?, ?, ?, ?, ?, 'SMS', 'DELIVERED', ?)
    ''', (emergency_id, emg_contact_name, emg_contact_phone, emg_relation, sms_text, now_iso))
    conn.commit()
    conn.close()

    log_incident_event(
        incident_id=emergency_id,
        event_type='EMERGENCY_CONTACT_NOTIFIED',
        actor='SYSTEM',
        related_entity=emg_contact_phone,
        description=f"Sent emergency SMS/WhatsApp distress alert to emergency contact {emg_contact_name} ({emg_relation}, {emg_contact_phone})."
    )

    # Pre-encode for WhatsApp / SMS one-click launch
    import urllib.parse
    encoded_sms = urllib.parse.quote(sms_text)
    clean_phone = emg_contact_phone.replace(' ', '').replace('-', '').replace('+', '')
    whatsapp_url = f"https://api.whatsapp.com/send?phone={clean_phone}&text={encoded_sms}"
    sms_url = f"sms:{clean_phone}?body={encoded_sms}"

    alert_data = {
        'recipient_name': emg_contact_name,
        'recipient_phone': emg_contact_phone,
        'recipient_relation': emg_relation,
        'message_content': sms_text,
        'sent_at': now_iso,
        'delivery_status': 'DELIVERED',
        'whatsapp_url': whatsapp_url,
        'sms_url': sms_url
    }

    return jsonify({
        'success': True,
        'action': 'SOS_TRIGGERED',
        'emergency_id': emergency_id,
        'assigned_ambulance': assigned_ambulance,
        'recommended_hospital': assigned_hospital,
        'address': address,
        'emergency_contact_alert': alert_data,
        'emergency_alert': alert_data,
        'candidate_ambulances': ranked_ambulances[:3] if ranked_ambulances else [],
        'candidate_hospitals': ranked_hospitals[:3] if ranked_hospitals else [],
        'tracking_url': f"/track/{emergency_id}"
    })

@app.route('/api/emergency/bystander', methods=['POST'])
def api_create_bystander():
    """
    Module 4.2: Handles Bystander incident report with casualty count, notes, and photo upload.
    Supports both JSON and Multipart-form payloads.
    """
    # Handle multipart form or JSON
    if request.is_json:
        data = request.get_json() or {}
        photo_url = None
    else:
        data = request.form.to_dict()
        photo_url = None
        if 'photo' in request.files:
            file = request.files['photo']
            if file and file.filename:
                import werkzeug.utils
                sec_name = f"bys_{uuid.uuid4().hex[:6]}_{werkzeug.utils.secure_filename(file.filename)}"
                save_path = os.path.join(app.config['UPLOAD_FOLDER'], sec_name)
                file.save(save_path)
                photo_url = f"/static/uploads/{sec_name}"

    emergency_id = f"INC-BYS-{uuid.uuid4().hex[:6].upper()}"

    lat = float(data.get('latitude', 12.9716))
    lng = float(data.get('longitude', 77.5946))
    emergency_type = data.get('emergency_type', 'Trauma/Accident')
    severity = data.get('severity', 'HIGH')
    witness_name = data.get('witness_name', 'Bystander Witness').strip() or 'Bystander Witness'
    witness_phone = data.get('witness_phone', '+91 99000 33444').strip() or '+91 99000 33444'
    # Incident notes are now optional per requirement 2
    raw_notes = data.get('witness_notes', '').strip()
    witness_notes = raw_notes if raw_notes else 'Bystander witness reported emergency incident at scene.'
    patient_count = int(data.get('patient_count', 1))
    
    raw_addr = data.get('address', '')
    if not raw_addr or 'Accident' in raw_addr or 'Location' in raw_addr:
        address = reverse_geocode(lat, lng)
    else:
        address = raw_addr

    now_iso = datetime.now().isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    INSERT INTO emergency_records
    (emergency_id, reporter_type, reporter_name, reporter_phone, emergency_type, severity, patient_count, patient_notes, latitude, longitude, address, status, is_sos, source, created_at)
    VALUES (?, 'BYSTANDER', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, 'BYSTANDER', ?)
    ''', (emergency_id, witness_name, witness_phone, emergency_type, severity, patient_count, witness_notes, lat, lng, address, now_iso))

    cursor.execute('''
    INSERT INTO bystander_reports (emergency_id, witness_name, witness_phone, witness_notes, photo_url, reported_at)
    VALUES (?, ?, ?, ?, ?, ?)
    ''', (emergency_id, witness_name, witness_phone, witness_notes, photo_url, now_iso))
    conn.commit()
    conn.close()

    log_incident_event(
        incident_id=emergency_id,
        event_type='BYSTANDER_REPORT_SUBMITTED',
        actor='BYSTANDER',
        description=f"Bystander report submitted by {witness_name} ({witness_phone}) for {patient_count} casualty(ies) at {address}. Notes: {witness_notes}"
    )

    # Allocate ambulance & recommend hospital
    ranked_ambulances = find_and_rank_ambulances(lat, lng, emergency_type, severity)
    assigned_ambulance = None
    if ranked_ambulances:
        assigned_ambulance = ranked_ambulances[0]
        ml_eta = eta_predictor.predict_eta(
            distance_km=assigned_ambulance['distance_km'],
            traffic_level='MODERATE',
            emergency_type=emergency_type
        )
        eta_minutes = ml_eta['predicted_eta_minutes']
        assign_ambulance_to_emergency(
            emergency_id=emergency_id,
            ambulance_id=assigned_ambulance['ambulance_id'],
            distance_km=assigned_ambulance['distance_km'],
            eta_mins=eta_minutes
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='AMBULANCE_ASSIGNED',
            actor='SYSTEM',
            related_entity=assigned_ambulance['ambulance_id'],
            previous_status='PENDING',
            new_status='ASSIGNED',
            description=f"Assigned ambulance {assigned_ambulance['vehicle_number']} (Driver: {assigned_ambulance['driver_name']}, ETA: ~{eta_minutes} mins)."
        )

    ranked_hospitals = recommend_and_rank_hospitals(lat, lng, emergency_type, severity)
    assigned_hospital = None
    if ranked_hospitals:
        assigned_hospital = ranked_hospitals[0]
        assign_hospital_to_emergency(
            emergency_id=emergency_id,
            hospital_id=assigned_hospital['hospital_id'],
            rank=1,
            score=assigned_hospital['total_score'],
            distance_km=assigned_hospital['distance_km']
        )
        log_incident_event(
            incident_id=emergency_id,
            event_type='HOSPITAL_CONNECTED',
            actor='SYSTEM',
            related_entity=assigned_hospital['hospital_id'],
            description=f"Connected with destination hospital {assigned_hospital['hospital_name']} (Beds: {assigned_hospital.get('available_emergency_beds', 'Ready')})."
        )

    return jsonify({
        'success': True,
        'emergency_id': emergency_id,
        'assigned_ambulance': assigned_ambulance,
        'recommended_hospital': assigned_hospital,
        'photo_url': photo_url,
        'tracking_url': f"/track/{emergency_id}"
    })

# ==============================================================================
# MISSION STAGE WORKFLOW & INCIDENT AUDIT APIS
# ==============================================================================

VALID_STAGE_ORDER = [
    'EMERGENCY_REQUESTED',
    'AMBULANCE_ASSIGNED',
    'MISSION_ACCEPTED',
    'EN_ROUTE_INCIDENT',
    'ARRIVED_INCIDENT',
    'PATIENT_PICKED_UP',
    'EN_ROUTE_HOSPITAL',
    'ARRIVED_HOSPITAL',
    'PATIENT_HANDED_OVER',
    'MISSION_COMPLETED'
]

STAGE_TRANSITIONS = {
    'PENDING': ['EMERGENCY_REQUESTED', 'AMBULANCE_ASSIGNED', 'CANCELLED'],
    'EMERGENCY_REQUESTED': ['AMBULANCE_ASSIGNED', 'CANCELLED'],
    'AMBULANCE_ASSIGNED': ['MISSION_ACCEPTED', 'CANCELLED'],
    'ASSIGNED': ['MISSION_ACCEPTED', 'EN_ROUTE_INCIDENT', 'CANCELLED'],
    'MISSION_ACCEPTED': ['EN_ROUTE_INCIDENT', 'CANCELLED'],
    'EN_ROUTE_INCIDENT': ['ARRIVED_INCIDENT', 'CANCELLED'],
    'EN_ROUTE_PATIENT': ['ARRIVED_INCIDENT', 'PATIENT_PICKED_UP', 'CANCELLED'], # legacy compatibility
    'ARRIVED_INCIDENT': ['PATIENT_PICKED_UP', 'CANCELLED'],
    'PATIENT_PICKED': ['EN_ROUTE_HOSPITAL', 'CANCELLED'], # legacy compatibility
    'PATIENT_PICKED_UP': ['EN_ROUTE_HOSPITAL', 'CANCELLED'],
    'EN_ROUTE_HOSPITAL': ['ARRIVED_HOSPITAL', 'CANCELLED'],
    'ARRIVED_HOSPITAL': ['PATIENT_HANDED_OVER', 'CANCELLED'],
    'PATIENT_HANDED_OVER': ['MISSION_COMPLETED', 'CANCELLED'],
    'MISSION_COMPLETED': [],
    'COMPLETED': [],
    'CANCELLED': []
}

@app.route('/api/mission/<emergency_id>/stage', methods=['POST'])
def api_update_mission_stage(emergency_id):
    """
    Section 6: Full 10-stage mission workflow.
    Validates allowed sequence of transitions, logs audit event,
    and updates ambulance availability when completed or cancelled.
    """
    data = request.get_json() or {}
    target_status = data.get('target_status', '').upper()
    ambulance_id = data.get('ambulance_id')
    actor = data.get('actor', 'DRIVER')
    notes = data.get('notes', '')
    lat = data.get('latitude')
    lng = data.get('longitude')
    speed = float(data.get('speed', 0.0))
    now_iso = datetime.now().isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM emergency_records WHERE emergency_id = ?", (emergency_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Emergency incident not found'}), 404

    current_status = row['status']
    allowed = STAGE_TRANSITIONS.get(current_status, [])
    
    if target_status not in allowed and target_status != current_status:
        conn.close()
        return jsonify({
            'error': f"Invalid stage transition from '{current_status}' to '{target_status}'.",
            'current_status': current_status,
            'allowed_transitions': allowed
        }), 400

    # Execute status transition
    cursor.execute("UPDATE emergency_records SET status = ? WHERE emergency_id = ?", (target_status, emergency_id))

    # Release ambulance when mission completed
    if target_status in ['MISSION_COMPLETED', 'COMPLETED']:
        cursor.execute("UPDATE emergency_records SET completed_at = ? WHERE emergency_id = ?", (now_iso, emergency_id))
        if ambulance_id:
            # Mark vehicle as physically free — driver shift_status governs on-duty separately
            cursor.execute('''
            UPDATE ambulances 
            SET is_available = 1,
                last_updated = ?
            WHERE ambulance_id = ?
            ''', (now_iso, ambulance_id))
    elif target_status == 'CANCELLED':
        cursor.execute("UPDATE emergency_records SET cancelled_at = ?, cancellation_reason = ? WHERE emergency_id = ?", (now_iso, notes or 'Cancelled by user/driver', emergency_id))
        if ambulance_id:
            cursor.execute('''
            UPDATE ambulances 
            SET is_available = CASE WHEN shift_status = 'ONLINE' THEN 1 ELSE 0 END,
                last_updated = ?
            WHERE ambulance_id = ?
            ''', (now_iso, ambulance_id))

    # If coordinates provided, record live tracking
    if lat is not None and lng is not None and ambulance_id:
        record_live_location(
            emergency_id=emergency_id,
            ambulance_id=ambulance_id,
            latitude=float(lat),
            longitude=float(lng),
            speed=speed,
            status=target_status,
            is_simulated=int(data.get('is_simulated', 0))
        )

    # Commit and close BEFORE calling log_incident_event (which opens its own connection)
    conn.commit()
    conn.close()

    # Log audit event (uses a fresh connection — must be AFTER conn.close())
    log_incident_event(
        incident_id=emergency_id,
        event_type=f"STAGE_{target_status}",
        actor=actor,
        related_entity=ambulance_id,
        previous_status=current_status,
        new_status=target_status,
        description=f"Mission stage advanced to {target_status}. {notes}".strip()
    )

    return jsonify({
        'success': True,
        'emergency_id': emergency_id,
        'previous_status': current_status,
        'current_status': target_status,
        'timestamp': now_iso,
        'message': f"Mission stage successfully transitioned to {target_status}."
    })

@app.route('/api/incidents', methods=['GET'])
def api_get_incidents():
    """
    Section 9: Persistent Incident Records API with search and multi-criteria filters.
    """
    search_q = request.args.get('search', '').strip()
    date_filter = request.args.get('date', '').strip()
    type_filter = request.args.get('type', '').strip()
    sos_filter = request.args.get('is_sos', '').strip()
    status_filter = request.args.get('status', '').strip()
    ambulance_filter = request.args.get('ambulance_id', '').strip()
    hospital_filter = request.args.get('hospital_id', '').strip()

    conn = get_db_connection()
    cursor = conn.cursor()

    sql = '''
    SELECT e.emergency_id, e.reporter_type, e.reporter_name, e.reporter_phone,
           e.emergency_type, e.severity, e.patient_count, e.patient_notes,
           e.latitude, e.longitude, e.address, e.status, e.is_sos, e.source, e.sos_timestamp,
           e.created_at, e.completed_at, e.cancelled_at, e.cancellation_reason,
           aa.ambulance_id, a.vehicle_number, a.driver_name, a.driver_phone,
           ha.hospital_id, h.hospital_name, h.area AS hospital_area,
           (SELECT COUNT(*) FROM incident_events ie WHERE ie.incident_id = e.emergency_id) AS event_count
    FROM emergency_records e
    LEFT JOIN ambulance_assignments aa ON e.emergency_id = aa.emergency_id
    LEFT JOIN ambulances a ON aa.ambulance_id = a.ambulance_id
    LEFT JOIN hospital_assignments ha ON e.emergency_id = ha.emergency_id
    LEFT JOIN hospitals h ON ha.hospital_id = h.hospital_id
    WHERE 1=1
    '''
    params = []

    if search_q:
        sql += " AND (e.emergency_id LIKE ? OR e.reporter_name LIKE ? OR e.address LIKE ?)"
        params.extend([f"%{search_q}%", f"%{search_q}%", f"%{search_q}%"])
    if date_filter:
        sql += " AND e.created_at LIKE ?"
        params.append(f"{date_filter}%")
    if type_filter:
        sql += " AND e.emergency_type = ?"
        params.append(type_filter)
    if sos_filter != '':
        sql += " AND e.is_sos = ?"
        params.append(int(sos_filter))
    if status_filter:
        if status_filter == 'ACTIVE':
            sql += " AND e.status NOT IN ('COMPLETED', 'CANCELLED', 'MISSION_COMPLETED')"
        elif status_filter == 'COMPLETED':
            sql += " AND e.status IN ('COMPLETED', 'MISSION_COMPLETED')"
        elif status_filter == 'CANCELLED':
            sql += " AND e.status = 'CANCELLED'"
        else:
            sql += " AND e.status = ?"
            params.append(status_filter)
    if ambulance_filter:
        sql += " AND aa.ambulance_id = ?"
        params.append(ambulance_filter)
    if hospital_filter:
        sql += " AND ha.hospital_id = ?"
        params.append(hospital_filter)

    sql += " ORDER BY e.created_at DESC"
    cursor.execute(sql, params)
    incidents = [dict(r) for r in cursor.fetchall()]
    conn.close()

    return jsonify({'success': True, 'total': len(incidents), 'incidents': incidents})

@app.route('/api/incidents/<incident_id>', methods=['GET'])
def api_get_incident_detail(incident_id):
    """
    Section 10: Complete incident details with chronological audit events timeline.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute('''
    SELECT e.*, 
           aa.ambulance_id, a.vehicle_number, a.ambulance_type, a.driver_name, a.driver_phone, a.driver_license,
           aa.assigned_at, aa.initial_distance_km, aa.estimated_eta_mins,
           ha.hospital_id, h.hospital_name, h.area AS hospital_area, h.specializations, h.contact_number AS hospital_contact
    FROM emergency_records e
    LEFT JOIN ambulance_assignments aa ON e.emergency_id = aa.emergency_id
    LEFT JOIN ambulances a ON aa.ambulance_id = a.ambulance_id
    LEFT JOIN hospital_assignments ha ON e.emergency_id = ha.emergency_id
    LEFT JOIN hospitals h ON ha.hospital_id = h.hospital_id
    WHERE e.emergency_id = ?
    ''', (incident_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({'error': 'Incident not found'}), 404

    incident = dict(row)

    # Fetch audit events in chronological order
    cursor.execute('''
    SELECT event_id, incident_id, event_type, actor, related_entity, previous_status, new_status, description, timestamp
    FROM incident_events
    WHERE incident_id = ?
    ORDER BY event_id ASC, timestamp ASC
    ''', (incident_id,))
    events = [dict(r) for r in cursor.fetchall()]

    # Fetch tracking points
    cursor.execute('''
    SELECT tracking_id, latitude, longitude, speed, timestamp, status, is_simulated
    FROM emergency_tracking
    WHERE emergency_id = ?
    ORDER BY tracking_id ASC
    ''', (incident_id,))
    tracking_points = [dict(r) for r in cursor.fetchall()]
    conn.close()

    return jsonify({
        'success': True,
        'incident': incident,
        'timeline': events,
        'tracking_points': tracking_points
    })

@app.route('/api/emergency/<emergency_id>/escalate', methods=['POST'])
def api_escalate_emergency(emergency_id):
    """
    Module 4.4: Escalates emergency when user check-in times out.
    """
    data = request.get_json() or {}
    notes = data.get('notes', 'Timeout: Citizen unresponsive on follow-up check.')
    result = trigger_no_response_escalation(emergency_id, notes)
    return jsonify(result)

@app.route('/api/tracking/<emergency_id>', methods=['GET'])
def api_get_tracking(emergency_id):
    """
    Module 4.7: Real-time tracking data, freshness, speed, and ETA.
    """
    tracking = get_latest_tracking(emergency_id)
    if not tracking:
        return jsonify({'error': 'Emergency not found'}), 404

    # Generate dynamic route polyline waypoints for Leaflet display
    case = tracking['case_info']
    curr = tracking['current_location']
    nav = tracking['navigation']

    route_waypoints = generate_route_waypoints(
        curr['latitude'], curr['longitude'],
        nav['target_latitude'], nav['target_longitude'],
        steps=20
    )
    tracking['route_polyline'] = route_waypoints

    return jsonify(tracking)

@app.route('/api/tracking/<emergency_id>/stream', methods=['GET'])
def api_tracking_stream(emergency_id):
    """
    Module 4.7: Server-Sent Events (SSE) real-time streaming endpoint.
    Streams live GPS and route updates directly to browser clients.
    """
    import time
    def event_stream():
        last_ts = None
        # Stream for up to 50 iterations or until client disconnects
        for _ in range(60):
            tracking = get_latest_tracking(emergency_id)
            if tracking:
                curr_ts = tracking['current_location']['last_updated']
                if curr_ts != last_ts:
                    last_ts = curr_ts
                    yield f"data: {json.dumps(tracking)}\n\n"
            time.sleep(2.0)

    return Response(stream_with_context(event_stream()), mimetype='text/event-stream')

@app.route('/api/tracking/ping', methods=['POST'])
def api_driver_ping():
    """
    Driver in-vehicle mobile GPS broadcast endpoint.
    """
    data = request.get_json() or {}
    emergency_id = data.get('emergency_id')
    ambulance_id = data.get('ambulance_id')
    lat = float(data.get('latitude', 0.0))
    lng = float(data.get('longitude', 0.0))
    speed = float(data.get('speed', 0.0))
    heading = float(data.get('heading', 0.0))
    status = data.get('status', 'EN_ROUTE_PATIENT')
    is_simulated = int(data.get('is_simulated', 0))

    if not emergency_id or not ambulance_id:
        return jsonify({'error': 'emergency_id and ambulance_id required'}), 400

    res = record_live_location(
        emergency_id=emergency_id,
        ambulance_id=ambulance_id,
        latitude=lat,
        longitude=lng,
        speed=speed,
        heading=heading,
        status=status,
        is_simulated=is_simulated
    )
    return jsonify(res)

@app.route('/api/tracking/<emergency_id>/sim_step', methods=['POST'])
def api_sim_step(emergency_id):
    """
    Advances simulation step along the route waypoints.
    """
    res = advance_simulation_step(emergency_id)
    return jsonify(res)

@app.route('/api/ambulances', methods=['GET'])
def api_get_ambulances():
    """Returns list of all ambulances."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM ambulances ORDER BY ambulance_id ASC")
    ambulances = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return jsonify({'ambulances': ambulances})

@app.route('/api/hospitals', methods=['GET'])
def api_get_hospitals():
    """Returns list of all hospitals and resource status."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    SELECT h.*, 
           (SELECT COUNT(*) FROM doctors d WHERE d.hospital_id = h.hospital_id AND d.is_on_duty = 1) AS on_duty_doctors
    FROM hospitals h 
    ORDER BY rating DESC
    ''')
    hospitals = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return jsonify({'hospitals': hospitals})

@app.route('/api/ambulance/<ambulance_id>/active_mission', methods=['GET'])
def api_ambulance_active_mission(ambulance_id):
    """
    Returns the currently active emergency mission assigned to a specific ambulance.
    Used by the in-vehicle driver cockpit.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    SELECT e.emergency_id, e.reporter_type, e.emergency_type, e.severity, e.patient_count,
           e.patient_notes, e.latitude, e.longitude, e.address, e.status, e.created_at, e.no_response_escalated,
           aa.assigned_at, aa.initial_distance_km, aa.estimated_eta_mins,
           h.hospital_id, h.hospital_name, h.latitude AS hospital_lat, h.longitude AS hospital_lng, h.area AS hospital_area, h.contact_number AS hospital_contact
    FROM ambulance_assignments aa
    JOIN emergency_records e ON aa.emergency_id = e.emergency_id
    LEFT JOIN hospital_assignments ha ON e.emergency_id = ha.emergency_id
    LEFT JOIN hospitals h ON ha.hospital_id = h.hospital_id
    WHERE aa.ambulance_id = ? AND e.status NOT IN ('COMPLETED', 'CANCELLED')
    ORDER BY aa.assigned_at DESC LIMIT 1
    ''', (ambulance_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return jsonify({'active': False, 'message': 'No active dispatch assignment for this unit.'})

    mission = dict(row)
    return jsonify({'active': True, 'mission': mission})

@app.route('/api/driver/profile/<ambulance_id>', methods=['GET', 'POST'])
def api_driver_profile(ambulance_id):
    """
    Returns or updates full driver & vehicle profile: Name, phone, license, vehicle number, type, base station, shift status.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        data = request.get_json() or {}
        driver_name = data.get('driver_name')
        driver_phone = data.get('driver_phone')
        driver_license = data.get('driver_license')
        vehicle_number = data.get('vehicle_number')

        cursor.execute('''
        UPDATE ambulances
        SET driver_name = COALESCE(?, driver_name),
            driver_phone = COALESCE(?, driver_phone),
            driver_license = COALESCE(?, driver_license),
            vehicle_number = COALESCE(?, vehicle_number),
            last_updated = ?
        WHERE ambulance_id = ?
        ''', (driver_name, driver_phone, driver_license, vehicle_number, datetime.now().isoformat(), ambulance_id))
        conn.commit()

    cursor.execute("SELECT * FROM ambulances WHERE ambulance_id = ?", (ambulance_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return jsonify({'error': 'Ambulance driver not found'}), 404
    driver_info = dict(row)
    return jsonify({'success': True, 'driver': driver_info})

@app.route('/api/driver/toggle_shift', methods=['POST'])
def api_driver_toggle_shift():
    """
    Login / Logout shift toggle:
    ONLINE: Driver available for emergency dispatch (is_available = 1).
    OFFLINE: Driver off-duty / unavailable (is_available = 0, excluded from allocation).
    """
    data = request.get_json() or {}
    ambulance_id = data.get('ambulance_id')
    shift_status = data.get('shift_status', 'ONLINE').upper()
    is_avail = 1 if shift_status == 'ONLINE' else 0
    now_iso = datetime.now().isoformat()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    UPDATE ambulances
    SET shift_status = ?, is_available = ?, last_updated = ?
    WHERE ambulance_id = ?
    ''', (shift_status, is_avail, now_iso, ambulance_id))
    conn.commit()
    conn.close()

    return jsonify({
        'success': True,
        'ambulance_id': ambulance_id,
        'shift_status': shift_status,
        'is_available': is_avail,
        'message': f"Shift status updated to {shift_status}."
    })

@app.route('/api/hospital/profile/<hospital_id>', methods=['GET'])
def api_hospital_profile(hospital_id):
    """
    Hospital Profile: Name, address, speciality, emergency contact,
    live doctor availability, and facility resource counts.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM hospitals WHERE hospital_id = ?", (hospital_id,))
    h_row = cursor.fetchone()
    if not h_row:
        conn.close()
        return jsonify({'error': 'Hospital not found'}), 404
    hospital = dict(h_row)
    if 'address' not in hospital or not hospital['address']:
        hospital['address'] = f"{hospital.get('area', 'Bengaluru Central')}, Bengaluru"
    if 'speciality' not in hospital or not hospital['speciality']:
        hospital['speciality'] = hospital.get('specializations') or hospital.get('hospital_type', 'Multi-Speciality Emergency')

    cursor.execute("SELECT * FROM doctors WHERE hospital_id = ? ORDER BY CASE WHEN status = 'AVAILABLE' THEN 1 WHEN status = 'BUSY' THEN 2 ELSE 3 END, doctor_name ASC", (hospital_id,))
    doctors = [dict(r) for r in cursor.fetchall()]

    cursor.execute("SELECT * FROM hospital_availability WHERE hospital_id = ?", (hospital_id,))
    resources = [dict(r) for r in cursor.fetchall()]
    conn.close()

    available_count = sum(1 for d in doctors if d.get('status') == 'AVAILABLE' and d.get('is_on_duty') == 1)

    return jsonify({
        'success': True,
        'hospital': hospital,
        'doctors': doctors,
        'total_doctors': len(doctors),
        'on_duty_doctors_count': available_count,
        'available_doctors_count': available_count,
        'resources': resources
    })

@app.route('/api/hospital/doctor_status', methods=['POST'])
def api_hospital_doctor_status():
    """
    Section 7: Updates individual doctor status (AVAILABLE, BUSY, OFFLINE).
    """
    data = request.get_json() or {}
    doctor_id = data.get('doctor_id')
    raw_status = data.get('status')
    if raw_status:
        status = raw_status.upper()
        is_on_duty = 1 if status == 'AVAILABLE' else 0
    else:
        is_on_duty = int(data.get('is_on_duty', 1))
        status = 'AVAILABLE' if is_on_duty == 1 else 'OFFLINE'

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE doctors SET is_on_duty = ?, status = ? WHERE doctor_id = ?", (is_on_duty, status, doctor_id))
    conn.commit()
    conn.close()

    return jsonify({'success': True, 'doctor_id': doctor_id, 'is_on_duty': is_on_duty, 'status': status})

@app.route('/api/doctors', methods=['GET'])
def api_get_doctors():
    """
    Returns on-duty doctors from database, optionally filtered by hospital_id.
    """
    hospital_id = request.args.get('hospital_id')
    conn = get_db_connection()
    cursor = conn.cursor()
    if hospital_id:
        cursor.execute("SELECT * FROM doctors WHERE hospital_id = ? ORDER BY is_on_duty DESC, doctor_name ASC", (hospital_id,))
    else:
        cursor.execute("SELECT * FROM doctors ORDER BY is_on_duty DESC, doctor_name ASC LIMIT 50")
    docs = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return jsonify({'doctors': docs})

@app.route('/api/hospital/prepare_bay', methods=['POST'])
def api_hospital_prepare_bay():
    """
    Module 4.10: Resuscitation Bay Reservation.
    Persists bay lock, assigned bay number, and timestamp in the database.
    """
    data = request.get_json() or {}
    emergency_id = data.get('emergency_id')
    hospital_id = data.get('hospital_id')
    bay_number = data.get('bay_number', 'Bay-1 (Trauma Resuscitation)')
    now_iso = datetime.now().isoformat()

    if not emergency_id:
        return jsonify({'error': 'emergency_id is required'}), 400

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
    UPDATE hospital_assignments
    SET bay_reserved = 1,
        bay_number = ?,
        bay_reserved_at = ?
    WHERE emergency_id = ?
    ''', (bay_number, now_iso, emergency_id))
    
    # Also log into emergency notes
    cursor.execute('''
    UPDATE emergency_records
    SET patient_notes = CASE 
        WHEN patient_notes IS NULL OR patient_notes = '' THEN ?
        ELSE patient_notes || ' | ' || ?
    END
    WHERE emergency_id = ?
    ''', (f"ER Bay Reserved: {bay_number}", f"ER Bay Reserved: {bay_number}", emergency_id))

    conn.commit()
    conn.close()

    return jsonify({
        'success': True,
        'emergency_id': emergency_id,
        'bay_number': bay_number,
        'bay_reserved': 1,
        'bay_reserved_at': now_iso,
        'message': f"Resuscitation {bay_number} successfully locked and prepared for Case {emergency_id}."
    })

@app.route('/api/hospital/pre_arrival_queue', methods=['GET'])
def api_hospital_pre_arrival_queue():
    """
    Module 4.10: Pre-arrival feed for ER staff showing inbound patients.
    """
    hospital_id = request.args.get('hospital_id')
    conn = get_db_connection()
    cursor = conn.cursor()

    sql = '''
    SELECT e.emergency_id, e.reporter_type, e.emergency_type, e.severity, e.patient_count,
           e.patient_notes, e.status, e.created_at, e.no_response_escalated,
           aa.ambulance_id, a.vehicle_number, a.ambulance_type, a.driver_name, a.driver_phone,
           ha.hospital_id, h.hospital_name, ha.selected_at, ha.bay_reserved, ha.bay_number, ha.bay_reserved_at,
           (SELECT speed FROM emergency_tracking t WHERE t.emergency_id = e.emergency_id ORDER BY tracking_id DESC LIMIT 1) AS current_speed,
           (SELECT latitude FROM emergency_tracking t WHERE t.emergency_id = e.emergency_id ORDER BY tracking_id DESC LIMIT 1) AS current_lat,
           (SELECT longitude FROM emergency_tracking t WHERE t.emergency_id = e.emergency_id ORDER BY tracking_id DESC LIMIT 1) AS current_lng
    FROM emergency_records e
    JOIN hospital_assignments ha ON e.emergency_id = ha.emergency_id
    JOIN hospitals h ON ha.hospital_id = h.hospital_id
    LEFT JOIN ambulance_assignments aa ON e.emergency_id = aa.emergency_id
    LEFT JOIN ambulances a ON aa.ambulance_id = a.ambulance_id
    WHERE e.status NOT IN ('COMPLETED', 'CANCELLED')
    '''
    params = []
    if hospital_id:
        sql += ' AND ha.hospital_id = ?'
        params.append(hospital_id)

    sql += ' ORDER BY e.created_at DESC'
    cursor.execute(sql, params)
    inbound_cases = [dict(r) for r in cursor.fetchall()]
    conn.close()

    return jsonify({'inbound_cases': inbound_cases})

@app.route('/api/analytics/hotspots', methods=['GET'])
def api_analytics_hotspots():
    """
    Module 4.11: Machine Learning DBSCAN spatial clustering for accident hotspots.
    """
    hotspots_data = analyze_accident_hotspots()
    return jsonify(hotspots_data)

@app.route('/api/analytics/performance', methods=['GET'])
def api_analytics_performance():
    """
    Module 4.12: System-wide emergency response analytics.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM emergency_records")
    total_emergencies = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM ambulances WHERE is_available = 1")
    available_amb = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM ambulances")
    total_amb = cursor.fetchone()[0]

    cursor.execute("SELECT AVG(response_time_minutes) FROM response_history")
    avg_resp = round(cursor.fetchone()[0] or 11.2, 1)

    cursor.execute("SELECT AVG(hospital_transit_time_minutes) FROM response_history")
    avg_transit = round(cursor.fetchone()[0] or 14.5, 1)

    cursor.execute('''
    SELECT emergency_type, COUNT(*) as count 
    FROM emergency_records 
    GROUP BY emergency_type
    ''')
    type_breakdown = [dict(r) for r in cursor.fetchall()]

    conn.close()

    return jsonify({
        'total_emergencies': total_emergencies,
        'ambulances': {
            'available': available_amb,
            'total': total_amb,
            'active_rate_pct': round(((total_amb - available_amb) / max(1, total_amb)) * 100, 1)
        },
        'avg_response_time_mins': avg_resp,
        'avg_hospital_transit_time_mins': avg_transit,
        'ml_eta_metrics': eta_predictor.metrics,
        'type_breakdown': type_breakdown
    })

@app.route('/api/ml/predict_eta', methods=['POST'])
def api_ml_predict_eta():
    """
    Module 4.9: Predict travel ETA on demand using ML model.
    """
    data = request.get_json() or {}
    dist = float(data.get('distance_km', 5.0))
    traffic = data.get('traffic_level', 'MODERATE')
    emg_type = data.get('emergency_type', 'General')

    result = eta_predictor.predict_eta(
        distance_km=dist,
        traffic_level=traffic,
        emergency_type=emg_type
    )
    return jsonify(result)

# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================

if __name__ == '__main__':
    print("=" * 60)
    print(" RESPONSYNC - Smart Emergency Response & Hospital Coordination")
    print(" Server starting on http://127.0.0.1:5000")
    print("=" * 60)
    app.run(host='0.0.0.0', port=5000, debug=True)
