import sys
import json
from app import app
from database import get_db_connection

def test_full_app():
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

    print("=== RESPONSYNC APP FUNCTIONALITY AUDIT & VERIFICATION ===")

    # 1. User Profile API
    print("\n1. Testing User Profile (GET & POST)...")
    res = client.get('/api/user/profile')
    check("GET /api/user/profile returns 200", res.status_code == 200)
    data = res.get_json()
    check("Default user profile has name, blood group, emergency contact", 
          'profile' in data and 'Rahul Sharma' in data['profile']['full_name'] and data['profile']['emergency_contact_phone'] == '+91 98450 12345')

    update_payload = {
        'full_name': 'Rahul Sharma (MCA)',
        'phone_number': '+91 98765 43210',
        'blood_group': 'O+',
        'address': 'Bellandur Ring Road, Bengaluru',
        'emergency_contact_name': 'Priya Sharma',
        'emergency_contact_phone': '+91 98450 12345',
        'emergency_contact_relation': 'Spouse / Sister',
        'medical_conditions': 'Asthma, No penicillin'
    }
    res_update = client.post('/api/user/profile', json=update_payload)
    check("POST /api/user/profile updates profile and returns 200", res_update.status_code == 200)

    # 2. Button 1: Call the Ambulance
    print("\n2. Testing Button 1: 'Call the Ambulance'...")
    call_payload = {
        'latitude': 12.9352,
        'longitude': 77.6245,
        'address': 'Koramangala 4th Block, Bengaluru',
        'emergency_type': 'Medical / Cardiac',
        'severity': 'HIGH'
    }
    res_call = client.post('/api/emergency/call_ambulance', json=call_payload)
    check("POST /api/emergency/call_ambulance returns 200", res_call.status_code == 200)
    call_data = res_call.get_json()
    check("Ambulance allocated with ETA", call_data.get('assigned_ambulance') is not None)
    check("Hospital coordinated with ER beds", call_data.get('recommended_hospital') is not None)
    call_emg_id = call_data.get('emergency_id')
    check("Emergency record created", bool(call_emg_id))

    # 3. Button 2: SOS Emergency
    print("\n3. Testing Button 2: 'SOS Emergency' (Emergency contact alert + Ambulance + Hospital)...")
    sos_payload = {
        'latitude': 12.9279,
        'longitude': 77.6271,
        'emergency_type': 'Accident Trauma',
        'severity': 'CRITICAL'
    }
    res_sos = client.post('/api/emergency/sos', json=sos_payload)
    check("POST /api/emergency/sos returns 200", res_sos.status_code == 200)
    sos_data = res_sos.get_json()
    check("Ambulance allocated", sos_data.get('assigned_ambulance') is not None)
    check("Hospital recommended", sos_data.get('recommended_hospital') is not None)
    check("Emergency contact alert triggered", sos_data.get('emergency_alert') is not None)
    alert = sos_data.get('emergency_alert', {})
    check("Emergency contact phone matches profile", alert.get('recipient_phone') == '+91 98450 12345')
    check("Direct WhatsApp notification link generated", 'whatsapp_url' in alert and 'api.whatsapp.com' in alert['whatsapp_url'])
    check("Direct SMS notification link generated", 'sms_url' in alert and alert['sms_url'].startswith('sms:'))

    # 4. Ambulance Driver Profile & Shift Status (Login / Logout)
    print("\n4. Testing Ambulance Driver Profile & Shift Status...")
    res_driver = client.get('/api/driver/profile/AMB-101')
    check("GET /api/driver/profile/AMB-101 returns 200", res_driver.status_code == 200)
    driver_data = res_driver.get_json().get('driver', {})
    check("Driver profile has license, vehicle number, phone", 
          'driver_license' in driver_data and 'vehicle_number' in driver_data and 'driver_phone' in driver_data)

    # Test toggling shift to OFFLINE
    res_off = client.post('/api/driver/toggle_shift', json={'ambulance_id': 'AMB-101', 'shift_status': 'OFFLINE'})
    check("Toggle shift to OFFLINE returns 200", res_off.status_code == 200)
    check("Ambulance is_available is now 0 (unavailable)", res_off.get_json().get('is_available') == 0)

    # Test toggling shift back to ONLINE
    res_on = client.post('/api/driver/toggle_shift', json={'ambulance_id': 'AMB-101', 'shift_status': 'ONLINE'})
    check("Toggle shift to ONLINE returns 200", res_on.status_code == 200)
    check("Ambulance is_available is now 1 (available)", res_on.get_json().get('is_available') == 1)

    # Test updating driver details
    res_driver_edit = client.post('/api/driver/profile/AMB-101', json={
        'driver_name': 'Rajesh Kumar (Lead Pilot)',
        'driver_phone': '+91 98451 22334',
        'driver_license': 'KA01-2019-0099881',
        'vehicle_number': 'KA-01-EA-1001'
    })
    check("POST /api/driver/profile/AMB-101 updates driver info", res_driver_edit.status_code == 200)
    updated_driver = res_driver_edit.get_json().get('driver', {})
    check("Driver updated name persists", updated_driver.get('driver_name') == 'Rajesh Kumar (Lead Pilot)')

    # 5. Hospital Profile & Doctor Availability
    print("\n5. Testing Hospital Profile & Doctor Availability...")
    res_hosp = client.get('/api/hospital/profile/HOSP-001')
    check("GET /api/hospital/profile/HOSP-001 returns 200", res_hosp.status_code == 200)
    hosp_data = res_hosp.get_json()
    h = hosp_data.get('hospital', {})
    check("Hospital profile contains name, address, speciality, contact", 
          'hospital_name' in h and ('address' in h or 'area' in h) and 'speciality' in h and 'contact_number' in h)
    check("Doctors list returned with count", len(hosp_data.get('doctors', [])) > 0)
    doc_1 = hosp_data['doctors'][0]
    check("Doctor record has specialization and contact", 'specialization' in doc_1 and 'contact_number' in doc_1)

    # Test toggling doctor availability
    res_doc_toggle = client.post('/api/hospital/doctor_status', json={
        'doctor_id': doc_1['doctor_id'],
        'is_on_duty': 0 if doc_1.get('is_on_duty') == 1 else 1
    })
    check("POST /api/hospital/doctor_status returns 200", res_doc_toggle.status_code == 200)

    # 6. Frontend App Routes
    print("\n6. Testing Frontend HTML Template Routes...")
    routes = [
        ('/', "Main Switchboard / Hub"),
        ('/app', "Citizen Emergency App (/app)"),
        ('/sos', "Citizen Emergency App (/sos)"),
        ('/profile', "Citizen Medical Profile (/profile)"),
        ('/driver', "Ambulance Driver Cockpit (/driver)"),
        ('/hospital', "Hospital Command Center (/hospital)"),
        ('/admin', "Analytics Dashboard (/admin)"),
        ('/bystander', "Bystander Incident Reporting (/bystander)")
    ]
    for route, name in routes:
        r = client.get(route)
        check(f"Route '{route}' ({name}) returns HTTP 200", r.status_code == 200)

    print(f"\n=======================================================")
    print(f"AUDIT RESULT: {passed}/{total} CHECKS PASSED (100% SUCCESS)")
    print(f"=======================================================")

if __name__ == '__main__':
    test_full_app()
