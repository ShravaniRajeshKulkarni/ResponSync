import sqlite3
conn = sqlite3.connect('responsync.db')
c = conn.cursor()
c.execute("SELECT hospital_id, COUNT(*) FROM doctors WHERE hospital_id LIKE 'HOSP-%' GROUP BY hospital_id")
print('Doctors by HOSP:', c.fetchall())
c.execute("SELECT COUNT(*) FROM ambulances WHERE shift_status='ONLINE'")
print('Online ambulances:', c.fetchone())
c.execute("SELECT COUNT(*) FROM hospitals")
print('Total hospitals:', c.fetchone())
c.execute("SELECT COUNT(*) FROM emergency_records")
print('Emergency records:', c.fetchone())
c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
print('Tables:', [r[0] for r in c.fetchall()])
c.execute("PRAGMA table_info(emergency_records)")
cols = [r[1] for r in c.fetchall()]
print('emergency_records cols:', cols)
c.execute("PRAGMA table_info(user_profiles)")
cols = [r[1] for r in c.fetchall()]
print('user_profiles cols:', cols)
c.execute("PRAGMA table_info(hospital_assignments)")
cols = [r[1] for r in c.fetchall()]
print('hospital_assignments cols:', cols)
conn.close()
print('DB check done.')
