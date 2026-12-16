$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot\mobile_app"
$source = Get-Content lib/main.dart -Raw
$pubspec = Get-Content pubspec.yaml -Raw
flutter create --platforms=android --org com.wastesetu --project-name waste_setu .
if ($LASTEXITCODE -ne 0) { throw 'flutter create failed' }
Set-Content lib/main.dart $source -Encoding utf8
Set-Content pubspec.yaml $pubspec -Encoding utf8
if (Test-Path test/widget_test.dart) { Remove-Item test/widget_test.dart }
$manifest = 'android/app/src/main/AndroidManifest.xml'
$xml = Get-Content $manifest -Raw
if ($xml -notmatch 'android:usesCleartextTraffic') { $xml = $xml.Replace('<application', '<uses-permission android:name="android.permission.INTERNET" /><uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" /><uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" /><application android:usesCleartextTraffic="true"')
}
Set-Content $manifest $xml -Encoding utf8
flutter pub get
if ($LASTEXITCODE -ne 0) { throw 'flutter pub get failed' }
flutter analyze
