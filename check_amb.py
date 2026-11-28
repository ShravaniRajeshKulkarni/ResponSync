import sqlite3
conn = sqlite3.connect('responsync.db', timeout=10)
conn.row_factory = sqlite3.Row
c = conn.cursor()
c.execute("SELECT ambulance_id, shift_status, is_available, driver_name FROM ambulances WHERE ambulance_id IN ('AMB-101','AMB-102','AMB-103')")
for r in c.fetchall():
    print(dict(r))
conn.close()
