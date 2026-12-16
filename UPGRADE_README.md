# Waste Setu upgrade
Copy your existing backend .env into the new backend directory locally; preserve the database name and JWT secret. Do not share it.
Backend: activate or create venv, pip install -r requirements.txt, python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000.
Mobile: flutter pub get; flutter run -d 3C15CD000XP00000 --dart-define=API_BASE=http://10.182.159.209:8000 (update IP).
Flow: household request -> recycler agree/counteroffer -> collector accept/collect/deliver -> recycler verify weight -> recycler reports cash/UPI -> household confirms receipt -> PDF receipt and tokens.
Household sets UPI ID in Profile. Recycler scans QR with another device or copies UPI ID. No gateway or automatic bank verification. Receipt is not a GST invoice.
Tracking is foreground polling every 15 seconds, only while collector opens tracking and enables sharing; route to recycler only, recycler must register GPS in Stations. No background tracking or WebSocket.
Existing completed records retained; old in-progress records may lack negotiated rate or actual weight; test new requests first. Old delivered records can be verified at default rate. No migration performed.
Python syntax checked only. Flutter SDK, Android build, MongoDB and payment flow not tested here. UI corrections are general because no screenshots supplied.
