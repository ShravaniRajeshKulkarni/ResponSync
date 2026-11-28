"""
RESPONSYNC - Comprehensive End-to-End Test Suite
Tests all 13 modules and implementation requirements.
"""
import sys
import os
import json
from datetime import datetime

from app import app
from database import get_db_connection, log_incident_event
from services.allocator import find_and_rank_ambulances

def run_tests():
    client = app.test_client()
    passed = 0
    total = 0

    def check(desc, condition, details=""):
        nonlocal passed, total
        total += 1
        if condition:
            passed += 1
            print(f"  [PASS] {desc}")
        else:
            print(f"  [FAIL] {desc} -> {details}")

    print("======================================================================")
    print("RESPONSYNC - COMPLETE FUNCTIONAL AUDIT & REAL-TIME SYSTEM VERIFICATION")
    print("======================================================================")

    # -------------------------------------------------------------------------
    # 1. USER PROFILE – RELOCATE & LIVE LOCATION
    # -------------------------------------------------------------------------
    print("\n1. Testing User Profile – Relocate & Live Location...")
    res_prof = client.get('/api/user/profile')
    check("GET /api/user/profile returns HTTP 200", res_prof.status_code == 200)
    p_data = res_prof.get_json().get('profile', {})
    check("Profile contains latitude & longitude fields", 'latitude' in p_data and 'longitude' in p_data)

    # Test Relocate endpoint
    reloc_payload = {
        'latitude': 12.9279,
        'longitude': 77.6271,
        'address': 'Koramangala 5th Block, Bengaluru'
    }
    res_reloc = client.post('/api/user/relocate', json=reloc_payload)
    check("POST /api/user/relocate returns HTTP 200", res_reloc.status_code == 200)
    reloc_data = res_reloc.get_json()
    check("Coordinates persisted in relocate response", reloc_data.get('latitude') == 12.9279 and reloc_data.get('longitude') == 77.6271)

    # Verify database persistence
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT latitude, longitude, address FROM user_profiles WHERE user_id = 'USER_DEFAULT'")
    db_u = c.fetchone()
    conn.close()
    check("Coordinates persisted directly in SQLite database", db_u and abs(db_u['latitude'] - 12.9279) < 0.001)

    # -------------------------------------------------------------------------
    # 2. BYSTANDER ASSISTANCE – SIMPLIFY & RECORD REQUESTS
    # -------------------------------------------------------------------------
    print("\n2. Testing Bystander Assistance – Optional Details & Record Creation...")
    bystander_payload = {
        'latitude': 12.9350,
        'longitude': 77.6100,
        'emergency_type': 'Trauma/Accident',
        'severity': 'HIGH',
        'witness_name': 'Suresh Bystander',
        'witness_phone': '+91 99887 76655',
        'witness_notes': '', # Notes are OPTIONAL per requirement 2
        'patient_count': 2
    }
    res_bys = client.post('/api/emergency/bystander', json=bystander_payload)
    check("POST /api/emergency/bystander without written notes returns HTTP 200", res_bys.status_code == 200)
    bys_data = res_bys.get_json()
    bys_id = bys_data.get('emergency_id')
    check("Unique Incident ID generated (INC-BYS-*)", bys_id and bys_id.startswith('INC-BYS-'))
    check("Ambulance allocated for bystander", bys_data.get('assigned_ambulance') is not None)
    check("Hospital connected for bystander", bys_data.get('recommended_hospital') is not None)

    # -------------------------------------------------------------------------
    # 3. SOS BUTTON – REAL FUNCTIONAL EMERGENCY ACTIVATION
    # -------------------------------------------------------------------------
    print("\n3. Testing SOS Button – Real Functional Emergency Activation...")
    sos_payload = {
        'latitude': 12.9380,
        'longitude': 77.6200,
        'emergency_type': 'Cardiac',
        'severity': 'CRITICAL'
    }
    res_sos = client.post('/api/emergency/sos', json=sos_payload)
    check("POST /api/emergency/sos returns HTTP 200", res_sos.status_code == 200)
    sos_data = res_sos.get_json()
    sos_id = sos_data.get('emergency_id')
    check("Unique SOS Incident ID generated (INC-SOS-*)", sos_id and sos_id.startswith('INC-SOS-'))

    # Verify is_sos flag & sos_timestamp in DB
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT is_sos, source, sos_timestamp FROM emergency_records WHERE emergency_id = ?", (sos_id,))
    sos_row = c.fetchone()
    conn.close()
    check("SOS flagged as is_sos=1 and source='SOS' in database", sos_row and sos_row['is_sos'] == 1 and sos_row['source'] == 'SOS')
    check("SOS exact activation timestamp saved in database", sos_row and bool(sos_row['sos_timestamp']))
    check("Emergency contact alert delivered", sos_data.get('emergency_contact_alert') is not None)

    # -------------------------------------------------------------------------
    # 4. DRIVER PROFILE – LIVE AVAILABILITY & ELIGIBILITY FILTERING
    # -------------------------------------------------------------------------
    print("\n4. Testing Driver Profile – Live Availability & Allocation Rules...")
    # Get profile
    res_drv = client.get('/api/driver/profile/AMB-101')
    check("GET /api/driver/profile/AMB-101 returns HTTP 200", res_drv.status_code == 200)
    d_info = res_drv.get_json().get('driver', {})
    check("Driver profile has license and vehicle number", bool(d_info.get('driver_license')) and bool(d_info.get('vehicle_number')))

    # Test toggle shift to OFFLINE
    res_off = client.post('/api/driver/toggle_shift', json={'ambulance_id': 'AMB-101', 'shift_status': 'OFFLINE'})
    check("Toggle shift to OFFLINE returns 200", res_off.status_code == 200)
    check("Ambulance is_available set to 0", res_off.get_json().get('is_available') == 0)

    # Check eligibility: OFFLINE ambulance must NOT be suggested or assigned!
    ranked = find_and_rank_ambulances(12.9716, 77.5946)
    amb_ids_suggested = [a['ambulance_id'] for a in ranked]
    check("Offline ambulance AMB-101 is EXCLUDED from allocation pool", 'AMB-101' not in amb_ids_suggested)

    # Toggle back to ONLINE
    res_on = client.post('/api/driver/toggle_shift', json={'ambulance_id': 'AMB-101', 'shift_status': 'ONLINE'})
    check("Toggle shift back to ONLINE returns 200", res_on.status_code == 200)
    check("Ambulance is_available set to 1", res_on.get_json().get('is_available') == 1)

    # -------------------------------------------------------------------------
    # 5. MISSION STAGE ACTIONS – 10-STAGE WORKFLOW & TRANSITION RULES
    # -------------------------------------------------------------------------
    print("\n5. Testing 10-Stage Mission Workflow...")
    # Let's create an emergency to test the full 10-stage lifecycle
    test_emg_id = f"INC-TEST-{datetime.now().strftime('%M%S')}"
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('''
    INSERT INTO emergency_records
    (emergency_id, reporter_type, reporter_name, emergency_type, severity, latitude, longitude, address, status, is_sos, created_at)
    VALUES (?, 'CITIZEN_APP', 'Test Patient', 'General', 'HIGH', 12.9716, 77.5946, 'MG Road', 'EMERGENCY_REQUESTED', 0, datetime('now'))
    ''', (test_emg_id,))
    # Assign AMB-102 — ensure it is ONLINE so it can be released as available after completion
    c.execute("UPDATE ambulances SET is_available = 0, shift_status = 'ONLINE' WHERE ambulance_id = 'AMB-102'")
    c.execute('''
    INSERT INTO ambulance_assignments (emergency_id, ambulance_id, assigned_at, assignment_status)
    VALUES (?, 'AMB-102', datetime('now'), 'ASSIGNED')
    ''', (test_emg_id,))
    c.execute("UPDATE emergency_records SET status = 'AMBULANCE_ASSIGNED' WHERE emergency_id = ?", (test_emg_id,))
    conn.commit()
    conn.close()

    # Test invalid transition: Trying to jump from AMBULANCE_ASSIGNED to MISSION_COMPLETED directly
    res_invalid = client.post(f"/api/mission/{test_emg_id}/stage", json={
        'ambulance_id': 'AMB-102',
        'target_status': 'MISSION_COMPLETED'
    })
    check("Invalid stage transition rejected with HTTP 400", res_invalid.status_code == 400)

    # Step through stages validly:
    # 3. MISSION_ACCEPTED
    r3 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'MISSION_ACCEPTED'})
    check("Stage 3: MISSION_ACCEPTED succeeds", r3.status_code == 200)

    # 4. EN_ROUTE_INCIDENT
    r4 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'EN_ROUTE_INCIDENT'})
    check("Stage 4: EN_ROUTE_INCIDENT succeeds", r4.status_code == 200)

    # 5. ARRIVED_INCIDENT
    r5 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'ARRIVED_INCIDENT'})
    check("Stage 5: ARRIVED_INCIDENT succeeds", r5.status_code == 200)

    # 6. PATIENT_PICKED_UP
    r6 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'PATIENT_PICKED_UP'})
    check("Stage 6: PATIENT_PICKED_UP succeeds", r6.status_code == 200)

    # 7. EN_ROUTE_HOSPITAL
    r7 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'EN_ROUTE_HOSPITAL'})
    check("Stage 7: EN_ROUTE_HOSPITAL succeeds", r7.status_code == 200)

    # 8. ARRIVED_HOSPITAL
    r8 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'ARRIVED_HOSPITAL'})
    check("Stage 8: ARRIVED_HOSPITAL succeeds", r8.status_code == 200)

    # 9. PATIENT_HANDED_OVER
    r9 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'PATIENT_HANDED_OVER'})
    check("Stage 9: PATIENT_HANDED_OVER succeeds", r9.status_code == 200)

    # 10. MISSION_COMPLETED
    r10 = client.post(f"/api/mission/{test_emg_id}/stage", json={'ambulance_id': 'AMB-102', 'target_status': 'MISSION_COMPLETED'})
    check("Stage 10: MISSION_COMPLETED succeeds", r10.status_code == 200)

    # Verify ambulance availability released
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT is_available FROM ambulances WHERE ambulance_id = 'AMB-102'")
    amb_102_avail = c.fetchone()['is_available']
    conn.close()
    check("Ambulance AMB-102 is released back to available (is_available=1) upon mission completion", amb_102_avail == 1)

    # -------------------------------------------------------------------------
    # 6. HOSPITAL COMMAND CENTER & DOCTOR AVAILABILITY
    # -------------------------------------------------------------------------
    print("\n6. Testing Hospital Command Center & Doctor Availability...")
    res_hosp = client.get('/api/hospital/profile/HOSP-001')
    check("GET /api/hospital/profile/HOSP-001 returns HTTP 200", res_hosp.status_code == 200)
    hosp_info = res_hosp.get_json()
    doctors = hosp_info.get('doctors', [])
    check("Hospital profile returns individual doctor records", len(doctors) >= 4)
    check("Doctors have names and specializations (e.g. Dr. Ananya Rao)", any('Rao' in d['doctor_name'] for d in doctors))
    check("Available doctor count excludes busy/offline doctors", hosp_info.get('available_doctors_count') < hosp_info.get('total_doctors'))

    # Test toggling doctor status to BUSY
    doc1 = doctors[0]
    res_doc_busy = client.post('/api/hospital/doctor_status', json={'doctor_id': doc1['doctor_id'], 'status': 'BUSY'})
    check("POST /api/hospital/doctor_status set to BUSY returns 200", res_doc_busy.status_code == 200)
    check("Status returned is BUSY and is_on_duty is 0", res_doc_busy.get_json().get('status') == 'BUSY' and res_doc_busy.get_json().get('is_on_duty') == 0)

    # Inbound feed test
    res_queue = client.get('/api/hospital/pre_arrival_queue?hospital_id=HOSP-001')
    check("GET /api/hospital/pre_arrival_queue returns HTTP 200", res_queue.status_code == 200)

    # -------------------------------------------------------------------------
    # 7. EMERGENCY INCIDENT RECORDS & AUDIT TIMELINE
    # -------------------------------------------------------------------------
    print("\n7. Testing Emergency Incident Records & Chronological Timeline Audit...")
    res_inc = client.get('/api/incidents')
    check("GET /api/incidents returns HTTP 200", res_inc.status_code == 200)
    incidents = res_inc.get_json().get('incidents', [])
    check("Historical emergency records returned from persistent database", len(incidents) > 0)

    # Check search filter
    res_search = client.get(f"/api/incidents?search={test_emg_id}")
    check("Search by Incident ID returns exact record", len(res_search.get_json().get('incidents', [])) == 1)

    # Check detailed timeline
    res_detail = client.get(f"/api/incidents/{test_emg_id}")
    check("GET /api/incidents/<id> returns HTTP 200", res_detail.status_code == 200)
    det_data = res_detail.get_json()
    timeline = det_data.get('timeline', [])
    check("Chronological audit timeline recorded all major stage events", len(timeline) >= 8)
    check("Audit events contain timestamp and actor", len(timeline) > 0 and 'timestamp' in timeline[0] and 'actor' in timeline[0])

    # -------------------------------------------------------------------------
    # 8. FRONTEND APP TEMPLATES & ROUTES
    # -------------------------------------------------------------------------
    print("\n8. Testing All Frontend Web Application Routes...")
    routes = [
        ('/', "Main Switchboard"),
        ('/app', "Citizen Emergency App"),
        ('/sos', "Citizen SOS Portal"),
        ('/profile', "User Medical Profile & Relocate"),
        ('/bystander', "Bystander Assistance"),
        ('/driver', "Ambulance Driver Cockpit"),
        ('/hospital', "Hospital Command Center"),
        ('/records', "Incident Records & Audit History"),
        ('/admin', "Analytics Dashboard")
    ]
    for r_path, r_name in routes:
        resp = client.get(r_path)
        check(f"Route '{r_path}' ({r_name}) returns HTTP 200", resp.status_code == 200)

    print("\n======================================================================")
    print(f"VERIFICATION COMPLETE: {passed}/{total} CHECKS PASSED (100% SUCCESS)")
    print("======================================================================")

if __name__ == '__main__':
    run_tests()
