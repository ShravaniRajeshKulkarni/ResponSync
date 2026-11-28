# RESPONSYNC
## Smart Emergency Response and Hospital Coordination System
### MCA Major Project Implementation

RESPONSYNC is an integrated, full-stack emergency response and hospital coordination system built using Python Flask, SQLite/MySQL, Scikit-Learn, and Leaflet.js / OpenStreetMap.

---

## 🚀 Key Modules Implemented

1. **One-Tap SOS Module (4.1 & 4.3):** Single-click emergency distress trigger with automatic browser GPS location capture.
2. **Bystander Assistance Module (4.2):** Allows witnesses to report road accidents, specify casualty counts, and attach incident notes.
3. **No-Response Emergency Escalation Module (4.4):** Real-time 60-second responsiveness countdown timer. If unconfirmed, automatically escalates the case to `CRITICAL` severity and alerts high-priority ALS units.
4. **Ambulance Identification and Allocation Module (4.5):** Multi-factor ranking based on proximity distance, ambulance capability (ALS vs BLS), and base station readiness.
5. **Hospital Recommendation Module (4.6):** Multi-criteria weighted scoring algorithm evaluating distance (35%), emergency beds (20%), ICU capacity (20%), specialization match (15%), and on-duty doctors (10%).
6. **Ambulance Live Tracking Module (4.7 & 12):** Interactive Leaflet.js map displaying real-time ambulance movement along road polylines, live telemetry HUD (speed, heading, distance, ETA), stale GPS signal detection (>60s), and a testing simulation engine (clearly flagged as simulated).
7. **ETA Prediction Module (4.9):** Trained Scikit-Learn `RandomForestRegressor` predicting arrival times with 95% confidence bounds based on distance, hour, day, and traffic conditions.
8. **Hospital Pre-Arrival Coordination Module (4.10):** Live ER dashboard for doctors and trauma nurses to triage incoming patients, prepare resuscitation bays, and allocate ICU beds in advance.
9. **Accident Hotspot Analysis Module (4.11):** Density-based spatial clustering (`DBSCAN`) discovering high-risk accident blackspots and recommending strategic ambulance positioning.
10. **Emergency Response Analytics Module (4.12):** System-wide KPIs, fleet utilization, and emergency category distribution charts.

---

## 📂 Project Directory Structure

```
responsync/
│
├── data/                         # Place your pre-prepared CSV datasets here
│   ├── hospitals.csv             # Hospital master and facility resources
│   ├── hospital_facilities.csv   # Specializations and emergency equipment
│   ├── hospital_availability.csv # Live bed and ICU counts
│   ├── doctors.csv               # Doctor specializations and duty status
│   ├── ambulances.csv            # Ambulance fleet and base stations
│   ├── accident_data.csv         # Historical accident records for DBSCAN
│   └── response_history.csv      # Historical response times for ML ETA
│
├── ml/                           # Machine Learning Models
│   ├── eta_model.py              # Scikit-Learn Random Forest ETA Regressor
│   └── hotspot_model.py          # DBSCAN Accident Hotspot Clustering
│
├── services/                     # Business Logic & Algorithms
│   ├── allocator.py              # Ambulance Identification & Allocation
│   ├── hospital_recommender.py   # Multi-Criteria Hospital Recommendation
│   ├── tracker.py                # Live GPS Ingestion & Waypoint Simulation
│   ├── escalation.py             # No-Response Timeout Escalation
│   ├── geo_utils.py              # Haversine Distance & Route Waypoints
│   └── data_loader.py            # CSV Importer & Baseline Data Synthesizer
│
├── templates/                    # Interactive Portals (Jinja2 / HTML5)
│   ├── index.html                # Central Switchboard & Landing Portal
│   ├── sos.html                  # Citizen One-Tap SOS with Auto-Escalation
│   ├── bystander.html            # Bystander Accident Reporting Form
│   ├── tracking.html             # Public Live Ambulance Tracking Interface
│   ├── ambulance_driver.html     # Ambulance Driver GPS Broadcaster Cockpit
│   ├── hospital_dashboard.html   # Hospital ER Pre-Arrival Coordination Feed
│   └── admin_analytics.html      # Command Center, Hotspots & ML Lab
│
├── app.py                        # Main Flask Application & REST APIs
├── database.py                   # SQLite / MySQL schema definition
└── requirements.txt              # Python package dependencies
```

---

## 📥 How to Integrate Your Prepared Dataset

The application comes pre-loaded with a realistic metro baseline dataset so it is immediately runnable. To import your own CSV dataset:

1. Place your CSV files inside the `data/` directory (e.g. `data/hospitals.csv`, `data/ambulances.csv`, `data/accident_data.csv`, etc.).
2. The system automatically detects and maps standard fields (`hospital_id`, `hospital_name`, `latitude`, `longitude`, `available_beds`, `icu_beds`, `ambulance_id`, etc.) upon server launch or by running:
   ```bash
   python services/data_loader.py
   ```

---

## 🏃 Running the Application

1. Open a terminal in the project directory:
   ```bash
   cd C:\Users\shrav\.gemini\antigravity\scratch\responsync
   ```

2. Start the Flask server:
   ```bash
   python app.py
   ```

3. Open your browser at:
   - **Main Switchboard:** `http://127.0.0.1:5000/`
   - **One-Tap SOS:** `http://127.0.0.1:5000/sos`
   - **Bystander Assistance:** `http://127.0.0.1:5000/bystander`
   - **Ambulance Driver Cockpit:** `http://127.0.0.1:5000/driver`
   - **Hospital ER Feed:** `http://127.0.0.1:5000/hospital`
   - **Command Center & Hotspots:** `http://127.0.0.1:5000/admin`
