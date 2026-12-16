# Waste Setu Android
Flutter source and FastAPI backend. Windows, existing Flutter SDK and Python required.

1. In backend, fill .env with MongoDB URI, Groq key and a random JWT secret (python -c "import secrets; print(secrets.token_hex(32))"). Database defaults to a new waste_setu_mobile database.
2. From backend: python -m venv venv; .\venv\Scripts\Activate.ps1; python -m pip install -r requirements.txt; python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
3. From project root in another PowerShell: powershell -ExecutionPolicy Bypass -File .\setup-mobile.ps1
4. cd mobile_app; flutter run -d emulator-5554
5. Register household, collector and recycler. Approve collector/recycler using backend/approve.py (inspect usage). Recycler must use My location on Stations to publish facility pin. Household selects approved recycler when scheduling. Refresh to see updates. Collector accepts, collects, delivers; recycler confirms. Tokens credited on completion based on listed weight; actual weight verification is not implemented.

Development source, not a verified APK. Flutter SDK unavailable in build environment. Backend syntax checked only; live database and AI require your credentials. Chat is single-turn; AI scan is separate from listing. Map shows current location and published stations, not live delivery routes. No negotiation, invoice export, full UI localization or profile editing yet. Indicative AI rates are not market prices. Do not deploy development HTTP configuration publicly.
